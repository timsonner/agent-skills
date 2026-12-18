"""GStreamer pipewiresrc pipeline delivering BGRx NumPy frames."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np

from portal_screencast import StreamHandle


@dataclass
class Frame:
    array: np.ndarray
    timestamp: float
    seq: int


class Capture:
    def __init__(self, handle: StreamHandle, *, fps: int = 4, width: int = 1280):
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        self._Gst = Gst
        self._handle = handle
        self._fps = fps
        self._width = width
        Gst.init(None)

        src_w, src_h = handle.stream_props["size"]
        height = round(src_h * width / src_w)
        self._height = height

        desc = (
            f"pipewiresrc fd={handle.pw_fd} path={handle.node_id} do-timestamp=true "
            "! videoconvert "
            "! videoscale "
            "! videorate "
            f"! video/x-raw,format=BGRx,width={width},height={height},framerate={fps}/1 "
            "! appsink name=sink emit-signals=true max-buffers=2 drop=true sync=false"
        )
        self._pipeline = Gst.parse_launch(desc)
        self._sink = self._pipeline.get_by_name("sink")
        self._sink.connect("new-sample", self._on_new_sample)

        self._lock = threading.Lock()
        self._latest: Optional[Frame] = None
        self._seq = 0
        self._errors: list[str] = []

        bus = self._pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_bus_message)

    def _on_bus_message(self, _bus, msg):
        Gst = self._Gst
        if msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            self._errors.append(f"{err}: {dbg}")
        return True

    def _on_new_sample(self, sink):
        Gst = self._Gst
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        buf = sample.get_buffer()
        caps_struct = sample.get_caps().get_structure(0)
        ok_w, w = caps_struct.get_int("width")
        ok_h, h = caps_struct.get_int("height")
        if not (ok_w and ok_h):
            return Gst.FlowReturn.ERROR
        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.ERROR
        try:
            arr = (
                np.frombuffer(mapinfo.data, dtype=np.uint8)
                .reshape((h, w, 4))
                .copy()
            )
        finally:
            buf.unmap(mapinfo)
        with self._lock:
            self._seq += 1
            self._latest = Frame(array=arr, timestamp=time.monotonic(), seq=self._seq)
        return Gst.FlowReturn.OK

    def start(self) -> None:
        Gst = self._Gst
        ret = self._pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            raise RuntimeError("pipeline failed to start")

    def stop(self) -> None:
        self._pipeline.set_state(self._Gst.State.NULL)

    def latest(self) -> Optional[Frame]:
        with self._lock:
            return self._latest

    @property
    def errors(self) -> list[str]:
        return list(self._errors)

    @property
    def frame_count(self) -> int:
        with self._lock:
            return self._seq

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height