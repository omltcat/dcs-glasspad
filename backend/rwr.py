"""Optional RWR draw sampling for the shared DX11 capture worker."""

import ctypes as ct
import struct
import time
from dataclasses import dataclass
from threading import Lock
from .reshade import Reader, open_map, view, close, unmap

_lock = Lock()


@dataclass(frozen=True)
class Profile:
    """Select one or two named alpha signatures of the same source size per pass.

    Each signature contains 64 row-major alpha means. The decoder owns all
    coordinate, symbol and threat semantics. An empty profile requests discovery.
    """

    sheets: tuple[tuple[str, bytes], ...] = ()
    width: int = 512
    height: int = 512
    max_vertices: int = 2048
    multiple: int = 1
    indexed_only: bool = False
    filter_discovery: bool = False

    def __post_init__(self):
        if not (
            1 <= self.width <= 16384
            and 1 <= self.height <= 16384
            and 1 <= self.max_vertices <= 2048
            and 1 <= self.multiple <= self.max_vertices
        ):
            raise ValueError("Invalid RWR draw bounds")
        if len(self.sheets) > 2 or len(dict(self.sheets)) != len(self.sheets):
            raise ValueError("Use distinct roles, at most two per pass")
        for name, sig in self.sheets:
            if (
                not name
                or not isinstance(sig, bytes)
                or len(sig) != 64
                or sum(sig) <= 128
            ):
                raise ValueError("Invalid alpha signature")


def alpha_signature(alpha: bytes, width: int, height: int) -> bytes:
    """Reduce top-down alpha bytes to the same sampled 8x8 grid as DX11.

    Args:
        alpha: One byte per pixel, without row padding.
        width: Source columns.
        height: Source rows.
    Returns:
        Row-major mean alpha per cell.
    """
    if width < 1 or height < 1 or len(alpha) != width * height:
        raise ValueError("Invalid alpha plane")
    sums = [0] * 64
    for y in range(256):
        row = (y * height // 256) * width
        for x in range(256):
            sums[(y // 32) * 8 + x // 32] += alpha[row + x * width // 256]
    return bytes(v // 1024 for v in sums)


def sample(pid, profile=Profile()):
    """Request a bounded sample from the existing GlassPad worker.

    Args:
        pid: Active simulator PID selected by the host.
        profile: Material and draw filters supplied by the aircraft.
    Returns:
        Counters, discovery descriptors and matched geometry for the aircraft decoder.
    Raises:
        RuntimeError: Missing or busy symbol provider.
        TimeoutError: No completed present within the sampling deadline.
    """
    with _lock:
        return _inspect(int(pid), profile)


HEADER = struct.Struct("<6I")
ROW = struct.Struct("<9I64s")
TAG = 0x35525752


def trace(reader, report_address):
    """Arm one frame only. A stock v5 producer never receives a request."""
    req, ack = (ct.c_uint32 * 2).from_address(reader.base + 24)
    if req:
        raise RuntimeError("Trace busy")
    for _ in range(60):
        reader.pulse()
        if ct.c_uint32.from_address(report_address).value == TAG:
            break
        time.sleep(0.02)
    else:
        raise RuntimeError("This producer lacks the draw trace")
    control = (ct.c_uint32 * 2).from_address(reader.base + 24)
    key = (control[1] + 1) & 0x7FFFFFFF or 1
    control[0] = key
    try:
        for _ in range(150):
            reader.pulse()
            if control[1] == key:
                data = ct.string_at(report_address, HEADER.size + ROW.size * 30)
                tag, n, draws, dropped, pending, ignored = HEADER.unpack_from(data)
                if tag != TAG or n > 30 or control[1] != key:
                    raise ValueError("Invalid trace")
                return dict(
                    draws=draws, dropped=dropped, pending=pending, otherFormats=ignored
                ), [ROW.unpack_from(data, HEADER.size + i * ROW.size) for i in range(n)]
            time.sleep(0.013)
        raise TimeoutError("No trace acknowledgement")
    finally:
        if control[0] == key:
            control[0] = 0


ITEM = 32 + 32768 + 4096 + 14 * 4100 + 160
SIZE = 144 + ITEM * 64


def _inspect(pid, profile):
    """Read one trace. Only the two material summaries are sent to the native side."""
    handle = open_map(6, False, f"Local\\GlassPad-Symbols-v1-{pid}")
    if not handle:
        raise RuntimeError("Symbol add-on is not loaded")
    try:
        base = view(handle, 6, 0, 0, SIZE + 3024 + 28 + 256 * 32)
    finally:
        close(handle)
    if not base:
        raise OSError("Cannot open symbol trace")
    try:
        if ct.c_uint32.from_address(base).value != 0x39525752:
            raise ValueError("Wrong trace version")
        refs = dict(profile.sheets)
        raw = b"".join(refs.values()).ljust(128, bytes(1))
        if len(raw) != 128:
            raise ValueError("Expected two material signatures")
        with Reader(pid) as reader:
            if ct.c_uint32.from_address(reader.base + 24).value:
                raise RuntimeError("Trace busy")
            options = base + SIZE + 3024
            params = struct.pack(
                "<6I",
                profile.width,
                profile.height,
                profile.max_vertices,
                profile.multiple,
                profile.indexed_only,
                0 if refs else (2 if profile.filter_discovery else 1),
            )
            ct.memmove(options, params, len(params))
            ct.memmove(base + 16, raw, 128)
            info, rows = trace(reader, base + SIZE)
            ack = ct.c_uint32.from_address(reader.base + 28).value
            _, seq, n, ignored = struct.unpack("<4I", ct.string_at(base, 16))
            if not ack or ack != seq or n > 64:
                raise RuntimeError("Trace changed")
            report = dict(info, recorded=n, skipped=ignored, materials=[], geometry=[])
            names = list(refs)
            count = ct.c_uint32.from_address(options + 24).value
            if count > 256:
                raise ValueError("Invalid descriptor count")
            fields = (
                "width",
                "height",
                "format",
                "indexed",
                "vertices",
                "instances",
                "slot",
                "hits",
            )
            report["candidates"] = [
                dict(zip(fields, row))
                for row in struct.iter_unpack(
                    "<8I", ct.string_at(options + 28, count * 32)
                )
            ]
            for row in rows:
                report["materials"].append(
                    dict(format=row[1], target=row[2], slot=row[8], alpha=row[-1])
                )
            for i in range(n):
                p = base + 144 + i * ITEM
                role, count, stride, isize, vb, ib, instances, topology = struct.unpack(
                    "<8I", ct.string_at(p, 32)
                )
                if (
                    role >= len(names)
                    or not 0 < vb <= 32768
                    or ib > 4096
                    or not 0 < stride <= 256
                    or vb % stride
                    or isize not in (0, 2, 4)
                    or ib != isize * count
                    or not 0 < count <= 2048
                ):
                    continue
                vertices = ct.string_at(p + 32, vb)
                indices = ct.string_at(p + 32 + 32768, ib)
                order = (
                    struct.unpack("<" + ("H" if isize == 2 else "I") * count, indices)
                    if isize
                    else range(count)
                )
                if max(order) >= vb // stride:
                    continue
                start = p + 32 + 32768 + 4096
                size = ct.c_uint32.from_address(start).value
                if size > 128:
                    continue
                report["geometry"].append(
                    dict(
                        sheet=names[role],
                        vertices=vertices,
                        order=tuple(order),
                        stride=stride,
                        topology=topology,
                        instances=instances,
                        constants=ct.string_at(start + 56, size),
                    )
                )
            if ct.c_uint32.from_address(base + 4).value != seq:
                raise RuntimeError("Trace changed")
            return report
    finally:
        unmap(base)
