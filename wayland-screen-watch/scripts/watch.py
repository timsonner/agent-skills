"""Model-agnostic Wayland desktop watch loop: capture, filter, write JPEGs, optional act."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    from actuator import Actuator

DEFAULT_DURATION = 45.0
DEFAULT_PERIOD = 3.0
DEFAULT_MAX_ACTIONS = 10
DEFAULT_SETTLE = 0.3


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Capture a Wayland desktop and write changed frames as JPEGs.",
    )
    p.add_argument(
        "--mode",
        choices=["observe", "act"],
        default="observe",
        help="observe: frames only. act: also run actions from --actions (default observe).",
    )
    p.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_DURATION,
        help=f"run duration in seconds (default {DEFAULT_DURATION})",
    )
    p.add_argument(
        "--period",
        type=float,
        default=DEFAULT_PERIOD,
        help=f"seconds between frame writes (default {DEFAULT_PERIOD})",
    )
    p.add_argument(
        "--width",
        type=int,
        default=1280,
        metavar="PX",
        help="capture width in pixels (default 1280)",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="directory for frame_NNNNNN.jpg (default: temporary directory)",
    )
    p.add_argument(
        "--actions",
        type=Path,
        default=None,
        help="act mode: JSONL file of actions (default stdin if act and omitted)",
    )
    p.add_argument(
        "--actuator",
        choices=["dry-run", "ydotool"],
        default="dry-run",
        help="dry-run or ydotool input (default dry-run)",
    )
    p.add_argument(
        "--max-actions",
        type=int,
        default=DEFAULT_MAX_ACTIONS,
        help=f"stop after this many actions in act mode (default {DEFAULT_MAX_ACTIONS})",
    )
    p.add_argument(
        "--settle",
        type=float,
        default=DEFAULT_SETTLE,
        help=f"seconds after each ydotool call (default {DEFAULT_SETTLE})",
    )
    return p.parse_args()


def _iter_actions(path: Path | None) -> Iterator[dict[str, Any]]:
    if path is not None:
        lines = path.read_text().splitlines()
    else:
        lines = sys.stdin.read().splitlines()
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        yield json.loads(line)


def _action_name(obj: dict[str, Any]) -> str:
    for key in ("action", "name", "kind", "type"):
        if key in obj:
            return str(obj[key])
    raise ValueError(f"action object missing action/name field: {obj!r}")


def _execute(action: dict[str, Any], actuator: Any) -> Any:
    from actuator import ActionLog

    name = _action_name(action)
    if name == "click":
        return actuator.click(
            int(action["x"]),
            int(action["y"]),
            action.get("button", "left"),
        )
    if name == "move":
        return actuator.move(int(action["x"]), int(action["y"]))
    if name == "type_text":
        return actuator.type_text(str(action["text"]))
    if name == "key":
        return actuator.key(str(action["combo"]))
    if name == "wait":
        return ActionLog(kind="wait", detail=str(action.get("reason", "")))
    return ActionLog(kind="unknown", detail=f"{name} {action}")


async def _main(args: argparse.Namespace) -> int:
    from actuator import ActionLog, DryRunActuator, YdotoolActuator
    from capture import Capture
    from dispatcher import Dispatcher
    from portal_screencast import open_screencast_session

    out_dir = args.out
    if out_dir is None:
        out_dir = Path(tempfile.mkdtemp(prefix="wayland-screen-watch-"))
    else:
        out_dir.mkdir(parents=True, exist_ok=True)

    action_queue: list[dict[str, Any]] = []
    if args.mode == "act":
        try:
            action_queue = list(_iter_actions(args.actions))
        except OSError as e:
            print(f"ERROR: cannot read actions: {e}", file=sys.stderr)
            return 2

    handle = await open_screencast_session()
    src_w, src_h = handle.stream_props["size"]

    cap = Capture(handle, fps=4, width=args.width)
    cap.start()
    jpeg_size = (cap.width, cap.height)
    src_size = (src_w, src_h)

    actuator: YdotoolActuator | DryRunActuator | None = None
    if args.mode == "act":
        if args.actuator == "ydotool":
            try:
                actuator = YdotoolActuator(
                    jpeg_size=jpeg_size, src_size=src_size, settle=args.settle
                )
            except RuntimeError as e:
                print(f"ERROR: ydotool actuator unavailable: {e}", file=sys.stderr)
                cap.stop()
                return 3
        else:
            actuator = DryRunActuator(jpeg_size=jpeg_size, src_size=src_size)

    disp = Dispatcher(hamming_threshold=5, jpeg_quality=80)
    stop = asyncio.Event()
    frame_written = 0
    actions_done = 0

    import gi

    gi.require_version("Gst", "1.0")

    async def glib_pump():
        from gi.repository import GLib

        ctx = GLib.MainContext.default()
        while not stop.is_set():
            while ctx.iteration(False):
                pass
            await asyncio.sleep(0.05)

    async def producer():
        last_seq = 0
        while not stop.is_set():
            f = cap.latest()
            if f is not None and f.seq != last_seq:
                disp.submit(f)
                last_seq = f.seq
            await asyncio.sleep(0.05)

    async def consumer():
        nonlocal frame_written, actions_done
        await asyncio.sleep(1.5)
        while not stop.is_set():
            slot = disp.take()
            if slot is None:
                print("no new frame")
            else:
                jpeg, seq = slot
                path = out_dir / f"frame_{seq:06d}.jpg"
                path.write_bytes(jpeg)
                frame_written += 1
                print(
                    f"path={path} seq={seq} jpeg_bytes={len(jpeg)} "
                    f"src_size={src_w}x{src_h}"
                )

            if args.mode == "act" and actuator is not None and action_queue:
                if actions_done >= args.max_actions:
                    print(f"max-actions ({args.max_actions}) reached")
                    stop.set()
                else:
                    act = action_queue.pop(0)
                    log = _execute(act, actuator)
                    actions_done += 1
                    reason = act.get("reason", "")
                    print(f"action {log.kind}: {log.detail}")
                    if reason:
                        print(f"  reason: {reason}")
                    if actions_done >= args.max_actions:
                        print(f"max-actions ({args.max_actions}) reached")
                        stop.set()

            try:
                await asyncio.wait_for(stop.wait(), timeout=args.period)
            except asyncio.TimeoutError:
                pass

    tasks = [
        asyncio.create_task(glib_pump()),
        asyncio.create_task(producer()),
        asyncio.create_task(consumer()),
    ]

    deadline = time.monotonic() + args.duration
    while time.monotonic() < deadline and not stop.is_set():
        await asyncio.sleep(0.2)

    stop.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    cap.stop()

    s = disp.stats()
    print(
        f"done frames_written={frame_written} captured={cap.frame_count} "
        f"dispatched={s.dispatched} consumed={s.consumed} actions={actions_done}"
    )
    return 0


def main() -> int:
    args = _parse_args()
    return asyncio.run(_main(args))


if __name__ == "__main__":
    sys.exit(main())