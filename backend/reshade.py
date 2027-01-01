"""Read the DX11 add-on's PID-specific map. Does not create a map or open a game process."""

import ctypes as ct
import logging
import struct
import threading
import time
from ctypes import wintypes as wt
from typing import NamedTuple

API = ct.WinDLL("kernel32", use_last_error=True)


def bind(name, result, *args):
    """Declare a Windows API signature, preserving pointer width on x64.

    Args:
        name: Kernel32 export.
        result: ctypes return type.
        *args: ctypes parameter types in declaration order.

    Returns:
        Typed function bound to Kernel32.
    """
    fn = getattr(API, name)
    fn.argtypes = args
    fn.restype = result
    return fn


open_map = bind("OpenFileMappingW", wt.HANDLE, wt.DWORD, wt.BOOL, wt.LPCWSTR)
view = bind(
    "MapViewOfFile", ct.c_void_p, wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ct.c_size_t
)
unmap = bind("UnmapViewOfFile", wt.BOOL, ct.c_void_p)
close = bind("CloseHandle", wt.BOOL, wt.HANDLE)
ticks = bind("GetTickCount", wt.DWORD)
# ABI v5 mirrors native/reshade/capture.cpp. The catalog and each channel
# have separate sequence counters. Pixel pages are committed on first use.
BASE = 16384
STRIDE = 4096 * 4096 * 4
CHANNELS = 8
MAGIC = 0x47503235
HEADER = struct.Struct("<8I")
SLOT = struct.Struct("<12I")
ENTRY = struct.Struct("<11I64s")
CATALOG = HEADER.size + CHANNELS * SLOT.size
STATUS = ("waiting", "ready", "missing", "unsupported", "failed")


class Unavailable(Exception):
    """The local producer has gone away or uses another ABI."""


class Candidate(NamedTuple):
    """One render-target view. Bind statistics refer to its last active frame."""

    id: int
    width: int
    height: int
    format: int
    age: int
    samples: int
    first_bind: int
    last_bind: int
    binds: int
    name: str
    slice: int = 0
    deferred: int = 0


class Target(NamedTuple):
    """Select a view at Present (zero) or at the end of its nth bind."""

    id: int
    bind: int = 0


class Image(NamedTuple):
    """A fresh, tightly packed BGRA8 image in top-down row order."""

    width: int
    height: int
    bgra: bytes
    stamp: int

    def png(self):
        """Encode this frame at native size using the existing viewport encoder."""
        from backend.viewport_stream import encode_bgra_to_png

        return encode_bgra_to_png(self.width, self.height, self.bgra)

    def crop(self, x: int, y: int, width: int, height: int) -> "Image":
        """Return a tightly packed BGRA sub-rectangle, clamped to the frame."""
        x = max(0, min(int(x), self.width - 1))
        y = max(0, min(int(y), self.height - 1))
        width = max(1, min(int(width), self.width - x))
        height = max(1, min(int(height), self.height - y))
        stride = self.width * 4
        row_bytes = width * 4
        rows = [
            self.bgra[row * stride + x * 4 : row * stride + x * 4 + row_bytes]
            for row in range(y, y + height)
        ]
        return Image(width, height, b"".join(rows), self.stamp)


class Reader:
    """Single writer of capture requests for one PID. Use as a context manager."""

    def __init__(self, pid):
        """Attach to the local mapping for pid.

        Raises:
            OSError: The add-on is absent or inaccessible.
            Unavailable: Producer version or signature mismatch.
        """
        key = f"Local\\GlassPad-DX11-v5-{int(pid)}"
        handle = open_map(6, False, key)
        if not handle:
            raise ct.WinError(ct.get_last_error())
        try:
            self.base = view(handle, 6, 0, 0, BASE + CHANNELS * STRIDE)
        finally:
            close(handle)
        if not self.base:
            raise ct.WinError(ct.get_last_error())
        self.requests = [None] * CHANNELS
        self.last = [None] * CHANNELS
        try:
            self.pulse()
        except Unavailable:
            self.close()
            raise

    def close(self):
        """Release the mapping view without affecting the game."""
        if self.base:
            unmap(self.base)
            self.base = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def pulse(self):
        """Keep the producer active for another 1.5 seconds."""
        if not self.base or HEADER.unpack(ct.string_at(self.base, HEADER.size))[:2] != (
            MAGIC,
            5,
        ):
            raise Unavailable("Producer closed or incompatible")
        ct.c_uint32.from_address(self.base + 12).value = ticks()

    def catalog(self):
        """Return stable candidate rows or None if a presentation overlaps the read."""
        self.pulse()
        for _ in range(4):
            seq = ct.c_uint32.from_address(self.base + 8).value
            if seq % 2:
                continue
            buf = ct.string_at(self.base, BASE)
            if seq != ct.c_uint32.from_address(self.base + 8).value:
                continue
            count = min(HEADER.unpack_from(buf)[5], 128)
            rows = []
            for i in range(count):
                *meta, name = ENTRY.unpack_from(buf, CATALOG + i * ENTRY.size)
                rows.append(
                    Candidate(
                        *meta[:9],
                        name.partition(b"\0")[0].decode("utf8", "replace"),
                        *meta[9:],
                    )
                )
            return sorted(rows)
        return None

    def poll(self, index, target, *, stale_ms=350):
        """Update one request and read only its matching generation.

        Args:
            stale_ms: Maximum pixel age in milliseconds, or None for static displays.
            index: Zero-based slot in the shared mapping.
            target: Target, integer view ID or None to release the channel.

        Returns:
            A status and optional Image. 'unchanged' retains the last good
            frame. Other non-ready statuses invalidate this channel only.
        """
        self.pulse()
        if not 0 <= index < CHANNELS:
            raise IndexError(index)
        if isinstance(target, int):
            target = Target(target)
        if target is None:
            target = Target(0)
        if not isinstance(target, Target) or not (
            0 <= target.id <= 0xFFFFFFFF and 0 <= target.bind <= 0xFFFFFFFF
        ):
            raise ValueError("Invalid render target")
        ptr = self.base + HEADER.size + index * SLOT.size
        request = (ct.c_uint32 * 3).from_address(ptr)
        if self.requests[index] != (request[0], target):
            # Publish both selection fields under one odd/even generation.
            gen = ((request[0] + 2) & 0xFFFFFFFE) or 2
            request[0] = gen - 1
            request[1], request[2] = target
            request[0] = gen
            self.requests[index] = (gen, target)
            self.last[index] = None
            return "waiting", None
        if not target.id:
            return "missing", None
        for _ in range(3):
            seq = ct.c_uint32.from_address(ptr + 12).value
            if seq % 2:
                continue
            gen, rid, occurrence, _, applied, actual, w, h, status, stamp, serial, _ = (
                SLOT.unpack(ct.string_at(ptr, SLOT.size))
            )
            if seq != ct.c_uint32.from_address(ptr + 12).value:
                continue
            if (
                (gen, target) != self.requests[index]
                or gen != applied
                or rid != actual
                or (rid, occurrence) != target
            ):
                return "waiting", None
            if status != 1:
                return STATUS[status] if status < len(STATUS) else "failed", None
            if not (16 <= w <= 4096 and 16 <= h <= 4096):
                return "failed", None
            if stale_ms is not None and (ticks() - stamp) & 0xFFFFFFFF > stale_ms:
                return "stale", None
            if self.last[index] == serial:
                return "unchanged", None
            pixels = ct.string_at(self.base + BASE + index * STRIDE, w * h * 4)
            if seq == ct.c_uint32.from_address(ptr + 12).value and request[0] == gen:
                self.last[index] = serial
                return "ready", Image(w, h, pixels, stamp)
        return "unchanged", None


class CaptureService:
    """Share a single polling thread across all live subscribers.

    Args:
        find_pid: Optional resolver for standalone tests. Defaults to DCS.exe.
        fps: Target polling frequency, independent of the viewport settings.
    """

    def __init__(self, find_pid=None, fps=30):
        from backend.vdd_manager import find_dcs_pid

        self.find_pid = find_pid or find_dcs_pid
        self.interval = 1 / fps
        self.lock = threading.Lock()
        self.clients = {}
        self.thread = None

    def subscribe_candidates(self, candidates, validate, *, stale_ms=350):
        """Try replacement views independently after mission or device changes.

        Args:
            candidates: Callable returning a finite ordered iterable of plausible
                IDs or Targets from the current catalog for this instrument.
            stale_ms: Maximum frame age in ms. None keeps static frames until view loss.
            validate: Aircraft-specific image check. Only accepted frames reach
                subscribers. Reject ambiguous images, including during reloads.

        Returns:
            A subscription using one slot regardless of the number of candidates.
        """
        return self.subscribe(
            _Candidates(candidates, stale_ms), validate, stale_ms=stale_ms
        )

    def subscribe(self, select, validate, *, stale_ms=350):
        """Reserve one channel and return a context-managed subscription.

        Args:
            select: Callable receiving Candidate rows, returning an ID, Target
                or None when this display cannot be identified.
            stale_ms: Maximum frame age in ms. None keeps static frames until view loss.
            validate: Callable accepting a single Image and returning a bool.

        Raises:
            ValueError: All native slots are in use.
        """
        if stale_ms is not None and (
            type(stale_ms) is not int or not 0 < stale_ms < 2**31
        ):
            raise ValueError("Expected positive milliseconds or None")
        with self.lock:
            index = next((i for i in range(CHANNELS) if i not in self.clients), None)
            if index is None:
                raise ValueError("All capture slots are in use")
            client = Subscription(self, index, select, validate, stale_ms)
            self.clients[index] = client
            if self.thread is None:
                self.thread = threading.Thread(
                    target=self._run, name="GlassPad-DX11", daemon=True
                )
                self.thread.start()
            return client

    def _run(self):
        """Reconnect after startup, PID changes or device loss. Idle when unused."""
        reader = None
        pid = None
        check = 0
        try:
            while True:
                start = time.monotonic()
                with self.lock:
                    if not self.clients:
                        self.thread = None
                        return
                    active = self.clients.copy()
                try:
                    if start >= check:
                        check = start + 0.4
                        current = self.find_pid()
                        if current != pid:
                            pid = current
                            if reader:
                                reader.close()
                                reader = None
                            for client in active.values():
                                client._offline()
                        if pid and reader is None:
                            reader = Reader(pid)
                    if reader:
                        rows = reader.catalog()
                        if rows is not None:
                            for index in range(CHANNELS):
                                client = active.get(index)
                                if client:
                                    client._poll(reader, rows)
                                else:
                                    reader.poll(index, None)
                except (OSError, Unavailable):
                    if reader:
                        reader.close()
                        reader = None
                    for client in active.values():
                        client._offline()
                time.sleep(max(0.001, self.interval - (time.monotonic() - start)))
        finally:
            if reader:
                reader.close()


class _Candidates:
    """Keep a verified view across reordering and rotate past failed probes."""

    def __init__(self, candidates, stale_ms=350):
        self.timeout = (
            max(0.8, stale_ms / 1000) if type(stale_ms) is int else float("inf")
        )
        self.candidates = candidates
        self.current = None
        self.tried = set()
        self.deadline = 0.0

    def reset(self):
        """IDs are scoped to a single producer lifetime."""
        self.current = None
        self.tried.clear()

    def __call__(self, rows):
        """Never request a disappeared ID, even if an adapter cached it."""
        live = {row.id for row in rows}
        choices = []
        for value in self.candidates(rows):
            target = Target(value) if isinstance(value, int) else value
            if target.id in live and target not in choices:
                choices.append(target)
        if not choices:
            self.reset()
            return None
        if self.current not in choices:
            self.tried.intersection_update(choices)
            if len(self.tried) == len(choices):
                # Release even a single stuck target for one poll. Retrying
                # the same ID without a release reuses its failed generation.
                self.reset()
                return None
            self.current = next(t for t in choices if t not in self.tried)
            self.deadline = time.monotonic() + self.timeout
        return self.current

    def observe(self, status):
        """Allow asynchronous GPU readback to settle without blocking peers."""
        if self.current is None:
            return
        if status in ("ready", "unchanged"):
            self.tried.clear()
            self.deadline = time.monotonic() + self.timeout
        elif status in ("rejected", "missing", "unsupported", "failed", "stale") or (
            time.monotonic() >= self.deadline
        ):
            self.tried.add(self.current)
            self.current = None


class Subscription:
    """A latest-frame cache shared by all browser clients of one channel."""

    def __init__(self, service, index, select, validate, stale_ms=350):
        """Associate aircraft callbacks with one worker-owned channel."""
        self.service, self.index = service, index
        self.stale_ms = stale_ms
        self.closed = False
        self.select, self.validate = select, validate
        self.result = ("offline", None)

    def _offline(self):
        """Discard probe history when a producer disappears or changes PID."""
        self.result = ("offline", None)
        if isinstance(self.select, _Candidates):
            self.select.reset()

    def _poll(self, reader, rows):
        """Isolate module errors and stale selections to this instrument."""
        try:
            target = self.select(tuple(rows))
            status, image = reader.poll(self.index, target, stale_ms=self.stale_ms)
            if image and not self.validate(image):
                status, image = "rejected", None
            if isinstance(self.select, _Candidates):
                self.select.observe(status)
            if status != "unchanged":
                self.result = status, image
        except Unavailable:
            raise
        except Exception:
            if self.result[0] != "error":
                logging.getLogger(__name__).exception(
                    "Instrument adapter failed in slot %d", self.index
                )
            self.result = "error", None

    def latest(self):
        """Return (status, Image or None). Never return an expired cached frame."""
        if self.closed:
            return "offline", None
        status, image = self.result
        if (
            image
            and self.stale_ms is not None
            and (ticks() - image.stamp) & 0xFFFFFFFF > self.stale_ms
        ):
            return "stale", None
        return status, image

    def close(self):
        """Release the slot when the aircraft or channel is deactivated."""
        with self.service.lock:
            self.closed = True
            if self.service.clients.get(self.index) is self:
                del self.service.clients[self.index]
            self.result = "offline", None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# Modules share this owner. One subscription per instrument, not per browser.
capture = CaptureService()
