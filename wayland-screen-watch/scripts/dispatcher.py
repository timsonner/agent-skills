"""Change-gated frame dispatch with JPEG encoding."""

from __future__ import annotations

import io
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

from capture import Frame


@dataclass
class DispatchStats:
    dispatched: int
    dropped_unchanged: int
    dropped_saturation: int
    consumed: int


def _phash(bgrx: np.ndarray, side: int = 8) -> int:
    gray = bgrx[..., :3].mean(axis=2)
    h, w = gray.shape
    yi = np.linspace(0, h - 1, side).astype(np.int32)
    xi = np.linspace(0, w - 1, side).astype(np.int32)
    sample = gray[np.ix_(yi, xi)]
    bits = (sample >= sample.mean()).astype(np.uint8).flatten()
    out = 0
    for b in bits:
        out = (out << 1) | int(b)
    return out


def _hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _to_jpeg(bgrx: np.ndarray, quality: int = 80) -> bytes:
    rgb = bgrx[..., [2, 1, 0]]
    img = Image.fromarray(rgb, mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


class Dispatcher:
    def __init__(
        self,
        *,
        hamming_threshold: int = 5,
        jpeg_quality: int = 80,
        verbose: bool = False,
    ):
        self._threshold = hamming_threshold
        self._jpeg_quality = jpeg_quality
        self._verbose = verbose
        self._lock = threading.Lock()
        self._slot: tuple[bytes, int] | None = None
        self._last_dispatched_hash: int | None = None
        self._stats = DispatchStats(0, 0, 0, 0)

    def submit(self, frame: Frame) -> None:
        h = _phash(frame.array)
        if (
            self._last_dispatched_hash is not None
            and _hamming(h, self._last_dispatched_hash) <= self._threshold
        ):
            self._stats.dropped_unchanged += 1
            return
        dist = (
            _hamming(h, self._last_dispatched_hash)
            if self._last_dispatched_hash is not None
            else "init"
        )
        jpeg = _to_jpeg(frame.array, quality=self._jpeg_quality)
        with self._lock:
            if self._slot is not None:
                self._stats.dropped_saturation += 1
            self._slot = (jpeg, frame.seq)
        self._last_dispatched_hash = h
        self._stats.dispatched += 1
        if self._verbose:
            print(f"[disp] seq={frame.seq} dispatched  hash_delta={dist}")

    def take(self) -> tuple[bytes, int] | None:
        with self._lock:
            slot = self._slot
            self._slot = None
        if slot is not None:
            self._stats.consumed += 1
            self._last_dispatched_hash = None
        return slot

    def stats(self) -> DispatchStats:
        return DispatchStats(**self._stats.__dict__)