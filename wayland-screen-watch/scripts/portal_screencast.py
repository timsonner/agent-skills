"""xdg-desktop-portal ScreenCast session with persist and restore token."""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dbus_next import BusType, Variant
from dbus_next.aio import MessageBus

TOKEN_PATH = Path(
    os.environ.get(
        "WAYLAND_SCREEN_WATCH_TOKEN_PATH",
        os.path.expanduser("~/.cache/wayland-screen-watch/restore_token"),
    )
)


def _load_token() -> str | None:
    try:
        return TOKEN_PATH.read_text().strip() or None
    except FileNotFoundError:
        return None


def _save_token(token: str | None) -> None:
    if not token:
        return
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(token)


PORTAL_BUS = "org.freedesktop.portal.Desktop"
PORTAL_OBJ = "/org/freedesktop/portal/desktop"
SC_IFACE = "org.freedesktop.portal.ScreenCast"
REQ_IFACE = "org.freedesktop.portal.Request"

PORTAL_INTROSPECT = """
<node>
  <interface name="org.freedesktop.portal.ScreenCast">
    <method name="CreateSession">
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="handle" direction="out"/>
    </method>
    <method name="SelectSources">
      <arg type="o" name="session_handle" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="handle" direction="out"/>
    </method>
    <method name="Start">
      <arg type="o" name="session_handle" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="o" name="handle" direction="out"/>
    </method>
    <method name="OpenPipeWireRemote">
      <arg type="o" name="session_handle" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="h" name="fd" direction="out"/>
    </method>
    <property name="AvailableSourceTypes" type="u" access="read"/>
    <property name="AvailableCursorModes" type="u" access="read"/>
    <property name="version" type="u" access="read"/>
  </interface>
</node>
"""

REQUEST_INTROSPECT = """
<node>
  <interface name="org.freedesktop.portal.Request">
    <method name="Close"/>
    <signal name="Response">
      <arg type="u" name="response"/>
      <arg type="a{sv}" name="results"/>
    </signal>
  </interface>
</node>
"""


@dataclass
class StreamHandle:
    pw_fd: int
    node_id: int
    session_handle: str
    restore_token: str | None
    devices_bitmask: int
    stream_props: dict[str, Any]


def _token() -> str:
    return "sa_" + secrets.token_hex(8)


def _request_path(bus: MessageBus, handle_token: str) -> str:
    sender = bus.unique_name[1:].replace(".", "_")
    return f"/org/freedesktop/portal/desktop/request/{sender}/{handle_token}"


def _unwrap(value: Any) -> Any:
    if isinstance(value, Variant):
        return _unwrap(value.value)
    if isinstance(value, dict):
        return {k: _unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_unwrap(v) for v in value)
    return value


class _Pending:
    def __init__(self, bus: MessageBus, handle_token: str, label: str):
        self._bus = bus
        self._handle_token = handle_token
        self._label = label
        self._future: asyncio.Future | None = None
        self._iface = None
        self._handler = None

    async def __aenter__(self):
        path = _request_path(self._bus, self._handle_token)
        proxy = self._bus.get_proxy_object(PORTAL_BUS, path, REQUEST_INTROSPECT)
        self._iface = proxy.get_interface(REQ_IFACE)
        self._future = asyncio.get_running_loop().create_future()

        def on_response(response: int, results: dict):
            if not self._future.done():
                self._future.set_result((response, _unwrap(results)))

        self._handler = on_response
        self._iface.on_response(on_response)
        return self

    async def __aexit__(self, *exc):
        if self._iface and self._handler:
            try:
                self._iface.off_response(self._handler)
            except Exception:
                pass

    async def wait(self) -> dict:
        response, results = await self._future
        if response != 0:
            kind = {1: "user cancelled", 2: "other error"}.get(response, f"unknown ({response})")
            raise RuntimeError(f"{self._label} failed: {kind}; results={results}")
        return results


async def open_screencast_session(
    *,
    restore_token: str | None = None,
    persist: bool = True,
    save_token: bool = True,
) -> StreamHandle:
    """ScreenCast-only session that supports persist_mode and restore_token."""
    bus = await MessageBus(bus_type=BusType.SESSION, negotiate_unix_fd=True).connect()
    proxy = bus.get_proxy_object(PORTAL_BUS, PORTAL_OBJ, PORTAL_INTROSPECT)
    sc = proxy.get_interface(SC_IFACE)

    sc_v = await sc.get_version()
    print(f"[portal-sc] ScreenCast v{sc_v}")
    if persist and sc_v < 4:
        print("[portal-sc] WARNING: ScreenCast<4 may not support restore_token", file=sys.stderr)

    if restore_token is None:
        restore_token = _load_token()
        if restore_token:
            print(f"[portal-sc] using cached restore_token ({restore_token[:8]}...)")

    ht = _token()
    async with _Pending(bus, ht, "ScreenCast.CreateSession") as p:
        await sc.call_create_session(
            {
                "handle_token": Variant("s", ht),
                "session_handle_token": Variant("s", _token()),
            }
        )
        results = await p.wait()
    session = results["session_handle"]
    print(f"[portal-sc] CreateSession ok  session={session}")

    ht = _token()
    sources_opts: dict[str, Variant] = {
        "handle_token": Variant("s", ht),
        "types": Variant("u", 1),
        "multiple": Variant("b", False),
        "cursor_mode": Variant("u", 2),
    }
    if persist:
        sources_opts["persist_mode"] = Variant("u", 2)
    if restore_token:
        sources_opts["restore_token"] = Variant("s", restore_token)
    async with _Pending(bus, ht, "ScreenCast.SelectSources") as p:
        await sc.call_select_sources(session, sources_opts)
        await p.wait()
    print(
        f"[portal-sc] SelectSources ok"
        f"{' persist' if persist else ''}{', restore' if restore_token else ''}"
    )

    ht = _token()
    async with _Pending(bus, ht, "ScreenCast.Start") as p:
        await sc.call_start(session, "", {"handle_token": Variant("s", ht)})
        if not restore_token:
            print("[portal-sc] Start invoked; consent dialog should appear now...")
        results = await p.wait()

    streams = results.get("streams") or []
    new_token = results.get("restore_token")
    if not streams:
        raise RuntimeError("ScreenCast.Start returned no streams")
    node_id, props = streams[0]
    print(f"[portal-sc] Start ok  streams={len(streams)}")
    print(f"[portal-sc]   stream[0]: node_id={node_id}  props={props}")
    if new_token:
        print(f"[portal-sc]   restore_token={new_token[:12]}... (len={len(new_token)})")
        if save_token:
            _save_token(new_token)
            print(f"[portal-sc]   saved to {TOKEN_PATH}")

    pw_fd = await sc.call_open_pipe_wire_remote(session, {})
    print(f"[portal-sc] OpenPipeWireRemote ok  fd={pw_fd}")

    return StreamHandle(
        pw_fd=pw_fd,
        node_id=node_id,
        session_handle=session,
        restore_token=new_token,
        devices_bitmask=0,
        stream_props=props,
    )