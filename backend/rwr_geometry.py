"""Geometry shared by live aircraft adapters and offline replay."""

import math
import struct


def _raw(value):
    """Live records contain bytes. JSON recordings contain hex strings."""
    return bytes.fromhex(value) if isinstance(value, str) else value


def sheet(path, width, height):
    """Read the alpha plane of a local uncompressed 32-bit TGA in display order."""
    data = path.read_bytes()
    if data[1:3] != bytes([0, 2]) or struct.unpack_from("<HHB", data, 12) != (
        width,
        height,
        32,
    ):
        raise ValueError(f"Expected {width}x{height} BGRA TGA at {path}")
    start = 18 + data[0]
    alpha = data[start + 3 : start + width * height * 4 : 4]
    rows = [alpha[i : i + width] for i in range(0, len(alpha), width)]
    if not data[17] & 32:
        rows.reverse()
    if data[17] & 16:
        rows = [row[::-1] for row in rows]
    return b"".join(rows)


def quad_centers(draw, cfg):
    """Yield UV centers for indexed triangle-list glyphs."""
    stride = draw["stride"]
    offset = cfg["uv_offset"]
    order = draw["order"]
    if (
        draw["topology"] != 4
        or stride != cfg["stride"]
        or not 0 <= offset <= stride - 8
        or len(order) % 6
    ):
        raise ValueError("Check topology, stride and UV offset")
    vertices = _raw(draw["vertices"])
    for start in range(0, len(order), 6):
        points = {
            struct.unpack_from("<2f", vertices, i * stride + offset)
            for i in order[start : start + 6]
        }
        if len(points) != 4 or any(not 0 <= v <= 1 for point in points for v in point):
            raise ValueError("Expected four normalized UV corners per glyph")
        u, v = (sum(axis) / 4 for axis in zip(*points))
        yield u, v


def glyph(draw, cfg):
    """Convert UV centers to profile-specific grid keys."""
    cols, rows = cfg["grid"]
    cells = []
    for u, v in quad_centers(draw, cfg):
        cells.append(
            str(min(int(u * cols), cols - 1) + cols * min(int(v * rows), rows - 1))
        )
    return draw["sheet"] + "/" + ",".join(cells)


def project(draws, cfg):
    """Solve the two-axis least-squares projection and validate the reticle.

    Args:
        draws: Ordered live or JSON geometry records from one frame.
        cfg: Aircraft-specific atlas, matrix and reticle calibration.
    Returns:
        Glyph keys and scope coordinates with positive y down.
    Raises:
        ValueError: Missing references, incompatible geometry or unstable basis.
    """
    keys = [glyph(d, cfg) for d in draws]
    count = cfg["reference_count"]
    if not 1 <= count <= len(keys) or any(
        k not in cfg["references"] for k in keys[-count:]
    ):
        raise ValueError("Missing trailing reticle marks")
    matrices = [
        struct.unpack_from("<16f", _raw(d["constants"])) for d in draws
    ]

    def vector(matrix, field):
        return tuple(matrix[i] for i in cfg[field])

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    x = vector(matrices[0], "axis_x")
    y = vector(matrices[0], "axis_y")
    xx, xy, yy = dot(x, x), dot(x, y), dot(y, y)
    det = xx * yy - xy * xy
    if not det > 1e-4 * (xx + yy) ** 2:
        raise ValueError("Unstable instrument basis")
    origin = vector(matrices[-1], "translation")
    coords = []
    for matrix in matrices:
        delta = [a - b for a, b in zip(vector(matrix, "translation"), origin)]
        dx, dy = dot(delta, x), dot(delta, y)
        coords.append(((dx * yy - dy * xy) / det, (dy * xx - dx * xy) / det))
    cx, cy = (sum(axis) / count for axis in zip(*coords[-count:]))
    scale = cfg["scale"]
    points = [
        (key, (a - cx) * scale, (cy - b) * scale) for key, (a, b) in zip(keys, coords)
    ]
    if any(not math.isfinite(math.hypot(a, b)) for _, a, b in points):
        raise ValueError("Nonfinite position")
    if any(
        abs(math.hypot(a, b) - cfg["reference_radius"]) > cfg["tolerance"]
        for _, a, b in points[-count:]
    ):
        raise ValueError("Reticle radius mismatch")
    if "opposite_tolerance" in cfg:
        arms = points[-count:]
        for _, a, b in arms:
            span = max(math.hypot(a - x, b - y) for _, x, y in arms)
            if abs(span - 2 * cfg["reference_radius"]) > cfg["opposite_tolerance"]:
                raise ValueError("Missing opposing reticle arm")
    return points[:-count]
