"""Generate the F-16C DED dot-matrix font from the local DCS install.

DCS ships the DED glyphs as ``IndicationResources/Displays/ded_font.dds`` inside
the F-16C module. We do not redistribute that atlas or a font extracted from
it; instead this module reads it from the player's own DCS install at runtime
through ``backend.dcs_manager.read_dcs_install_file`` (the core's single point
of access for external DCS files) and writes ``frontend/fonts/DedMatrix.ttf``
for the local web server.

The atlas is a 512x468 uncompressed 32-bit DDS texture of 8x9 cells (64x52 px).
Characters are built on a 6x9 dot grid with a 4 px dot pitch, and DCS's own
``DED_utilities.lua`` places columns 8 units apart and rows 13 units apart, so
one dot pitch == one layout unit. The generated TTF uses:

    unitsPerEm = 13 units (one row pitch == 1em)
    advance    =  8 units (one column pitch)
    1 unit     = 64 font units

so CSS ``font-size: <row pitch>`` gives exactly the cockpit proportions.
Only the Python standard library is required.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from backend.dcs_manager import read_dcs_install_file

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
DEFAULT_OUT = FRONTEND_DIR / "fonts" / "DedMatrix.ttf"
ATLAS_RELATIVE = Path("Mods/aircraft/F-16C/Cockpit/IndicationResources/Displays/ded_font.dds")
DEFAULT_DCS_ROOTS = (
    Path(r"C:\Program Files\Eagle Dynamics\DCS World"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\DCSWorld"),
    Path.home() / ".local/share/Steam/steamapps/common/DCSWorld",
)

CELL_W, CELL_H = 64, 52
ATLAS_COLS = 8
DOT = 4                      # dot pitch in texture pixels
U = 64                       # font units per layout unit (dot pitch)
EM = 13 * U                  # unitsPerEm = 13 units (row pitch)
ADV = 8 * U                  # advance width = 8 units (column pitch)
FONT_MIN_SIZE = 1024         # bytes; smaller files are treated as corrupt/partial

# Cell index (0-based, row-major in the atlas) -> character codes, taken from
# font_DED_chars in the F-16C Cockpit/Scripts/fonts.lua.
CELL_CHARS: list[tuple[int, ...]] = []
CELL_CHARS += [(ord(c),) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]        # 0..25
CELL_CHARS += [(ord(c),) for c in "1234567890"]                        # 26..35
CELL_CHARS += [(ord("a"), 0x2195)]                                     # 36 up/down triangles
CELL_CHARS += [(ord("("),), (ord(")"),), (ord("<"),), (ord(">"),)]      # 37..40
CELL_CHARS += [(ord("["),), (ord("]"),), (ord("+"),), (ord("-"),)]      # 41..44
CELL_CHARS += [(ord("*"),), (ord("/"),), (ord("="),)]                  # 45..47
CELL_CHARS += [(ord("o"), 0x00B0)]                                     # 48 degree ring
CELL_CHARS += [(ord("|"),)]                                            # 49
CELL_CHARS += [(ord("d"), 0x2193)]                                     # 50 arrow down
CELL_CHARS += [(ord("u"), 0x2191)]                                     # 51 arrow up
CELL_CHARS += [(ord("."),), (ord(","),), (ord("!"),), (ord("?"),)]      # 52..55
CELL_CHARS += [(ord(":"),), (ord(";"),), (ord("&"),), (ord("_"),)]      # 56..59
CELL_CHARS += [(ord("'"),), (ord('"'),), (ord("%"),), (ord("#"),)]      # 60..63
CELL_CHARS += [(ord("@"),), (ord(" "),)]                               # 64..65
assert len(CELL_CHARS) == 66


@dataclass(frozen=True)
class AtlasSource:
    """Location of a DCS F-16C atlas, tracking the install root when known.

    Attributes:
        root: DCS World install root, or ``None`` for a user-supplied exact path.
        path: Full path to ``ded_font.dds`` (used for diagnostics).
    """

    root: Path | None
    path: Path


def resolve_atlas(
    explicit: str | Path | None = None,
    dcs_install_dir: str | Path | None = None,
) -> AtlasSource:
    """Locate the F-16C ``ded_font.dds`` atlas in the player's DCS install.

    Args:
        explicit: Exact atlas path (or a DCS install root containing it).
        dcs_install_dir: DCS World install root from the launcher preferences.

    Returns:
        Atlas source with the install root when the atlas was found via one.

    Raises:
        FileNotFoundError: If no candidate exists (lists every probed path).
    """
    if explicit:
        path = Path(explicit).expanduser()
        root = path if path.is_dir() else None
        if root:
            path = root / ATLAS_RELATIVE
        if not path.is_file():
            raise FileNotFoundError(f"Atlas not found: {path}")
        return AtlasSource(root, path)

    candidates: list[AtlasSource] = []
    env = os.environ.get("DCS_F16C_ATLAS")
    if env:
        candidates.append(AtlasSource(None, Path(env).expanduser()))
    roots: list[Path] = []
    if dcs_install_dir:
        roots.append(Path(dcs_install_dir).expanduser())
    roots.extend(DEFAULT_DCS_ROOTS)
    candidates.extend(AtlasSource(root, root / ATLAS_RELATIVE) for root in roots)

    for source in candidates:
        if source.path.is_file():
            return source

    probed = "\n  - ".join(str(s.path) for s in candidates)
    raise FileNotFoundError(
        "Could not locate the DCS F-16C DED atlas. Set the DCS Install folder in the "
        "launcher, pass --atlas/--dcs-dir, or set DCS_F16C_ATLAS.\n"
        f"Probed:\n  - {probed}"
    )


def read_atlas_bytes(source: AtlasSource) -> bytes:
    """Read atlas bytes through the core's single DCS-file access point.

    Args:
        source: Atlas location from :func:`resolve_atlas`.

    Returns:
        Raw DDS bytes.

    Raises:
        OSError: If the atlas cannot be read.
        ValueError: If the relative path escapes the install root.
    """
    if source.root is not None:
        return read_dcs_install_file(source.root, ATLAS_RELATIVE)
    return source.path.read_bytes()


def extract_glyph_dots(data: bytes) -> list[list[tuple[int, int]]]:
    """Read lit dots from the uncompressed 32-bit DDS atlas with stdlib only.

    Args:
        data: Raw bytes of the DCS ``ded_font.dds`` texture.

    Returns:
        List of 66 glyph dot lists in atlas cell order.

    Raises:
        ValueError: If the DDS header is not an uncompressed 32-bit RGBA image.
    """

    dw_size, _flags, height, width, pitch, _depth, _mips = struct.unpack_from("<7I", data, 4)
    _pf_size, pf_flags, fourcc, rgb_bits, _r, _g, _b, a_mask = struct.unpack_from(
        "<II4sIIIII", data, 76
    )
    # DDPF_RGB = 0x40, DDPF_ALPHAPIXELS = 0x1. Only plain BGRA (alpha in byte 3)
    # textures are supported; DCS's ded_font.dds uses exactly this layout.
    if fourcc.strip(b"\0") or rgb_bits != 32 or not (pf_flags & 0x40) or a_mask != 0xFF000000:
        raise ValueError("Unsupported DDS pixel format in atlas")
    row_stride = pitch or width * 4
    base = 4 + dw_size
    min_h = (len(CELL_CHARS) + ATLAS_COLS - 1) // ATLAS_COLS * CELL_H
    if width < ATLAS_COLS * CELL_W or height < min_h or row_stride < width * 4:
        raise ValueError(f"Unexpected DDS dimensions {width}x{height}")
    if base + height * row_stride > len(data):
        raise ValueError("Truncated DDS payload")

    def alpha(x: int, y: int) -> int:
        return data[base + y * row_stride + x * 4 + 3]

    glyphs: list[list[tuple[int, int]]] = []
    for idx in range(len(CELL_CHARS)):
        r, c = divmod(idx, ATLAS_COLS)
        dots: list[tuple[int, int]] = []
        for gy in range(9):
            for gx in range(6):
                total = 0
                for dy in range(DOT):
                    for dx in range(DOT):
                        total += alpha(
                            c * CELL_W + 20 + gx * DOT + dx,
                            r * CELL_H + 8 + gy * DOT + dy,
                        )
                if total / (DOT * DOT) > 120:
                    dots.append((gx, gy))
        glyphs.append(dots)
    return glyphs


def glyph_contours(dots: list[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Merge horizontal dot runs into rectangles; each contour is clockwise.

    Args:
        dots: Lit dot (col, row) positions.

    Returns:
        Rectangle contours in font units.
    """
    rows: dict[int, list[int]] = {}
    for gx, gy in dots:
        rows.setdefault(gy, []).append(gx)
    contours = []
    for gy in sorted(rows):
        xs = sorted(rows[gy])
        y0 = (10 - gy) * U
        y1 = y0 + U
        start = prev = xs[0]
        for x in xs[1:] + [None]:
            if x is not None and x == prev + 1:
                prev = x
                continue
            x0 = (start + 1) * U
            x1 = (prev + 2) * U
            contours.append([(x0, y0), (x0, y1), (x1, y1), (x1, y0)])
            if x is not None:
                start = prev = x
    return contours


def build_glyf(contours: list[list[tuple[int, int]]]) -> bytes:
    """Encode one simple glyph's rectangle contours into ``glyf`` bytes.

    Args:
        contours: Rectangle contours in font units.

    Returns:
        Padded TrueType simple glyph data.
    """
    if not contours:
        return b""
    pts = [p for c in contours for p in c]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    data = bytearray()
    data += struct.pack(">hhhhh", len(contours), min(xs), min(ys), max(xs), max(ys))
    end = -1
    for c in contours:
        end += len(c)
        data += struct.pack(">H", end)
    data += struct.pack(">H", 0)  # instructionLength
    data += bytes([0x01] * len(pts))  # on-curve, 16-bit deltas
    px = 0
    for x, _ in pts:
        data += struct.pack(">h", x - px)
        px = x
    py = 0
    for _, y in pts:
        data += struct.pack(">h", y - py)
        py = y
    if len(data) % 4:
        data += b"\0" * (4 - len(data) % 4)
    return bytes(data)


def checksum(data: bytes) -> int:
    """Return the TrueType table checksum for ``data`` (padded to 4 bytes)."""
    if len(data) % 4:
        data = data + b"\0" * (4 - len(data) % 4)
    total = 0
    for (v,) in struct.iter_unpack(">I", data):
        total = (total + v) & 0xFFFFFFFF
    return total


def pad4(b: bytes) -> bytes:
    """Pad ``b`` to a multiple of four bytes."""
    return b + b"\0" * ((4 - len(b) % 4) % 4)


def build_ttf_bytes(dots: list[list[tuple[int, int]]]) -> bytes:
    """Assemble a minimal TTF from the extracted glyph dot matrices.

    Args:
        dots: 66 glyph dot lists in :data:`CELL_CHARS` order.

    Returns:
        Complete TrueType font file bytes.
    """
    glyph_render = [(d, glyph_contours(d)) for d in dots]
    num_glyphs = len(dots) + 1  # glyph 0 = .notdef (empty)

    glyf = bytearray()
    loca = [0, 0]  # .notdef has zero length; glyf starts at offset 0
    boxes = []
    for _d, contours in glyph_render:
        pts = [p for c in contours for p in c]
        if pts:
            box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
        else:
            box = (0, 0, 0, 0)
        glyf += build_glyf(contours)
        loca.append(len(glyf))
        boxes.append(box)

    nonempty = [b for b in boxes if b != (0, 0, 0, 0)]
    x_min = min(b[0] for b in nonempty)
    y_min = min(b[1] for b in nonempty)
    x_max = max(b[2] for b in nonempty)
    y_max = max(b[3] for b in nonempty)
    max_pts = max(sum(len(c) for c in contours) for _, contours in glyph_render)
    max_contours = max(len(contours) for _, contours in glyph_render)

    epoch = int(time.time()) + 2082844800  # seconds since 1904-01-01
    head = struct.pack(
        ">IIIIHHqqhhhhHHhhh",
        0x00010000, 0x00010000, 0, 0x5F0F3CF5,
        0x0003, EM, epoch, epoch,
        x_min, y_min, x_max, y_max,
        0, 8, 2, 1, 0,
    )
    hhea = struct.pack(
        ">IhhhHhhhhhhhhhhhH",
        0x00010000, EM, 0, 0, ADV,
        64, 64, 448, 1, 0, 0,
        0, 0, 0, 0, 0, num_glyphs,
    )
    maxp = struct.pack(
        ">IHHHHHHHHHHHHHH",
        0x00010000, num_glyphs, max_pts, max_contours,
        0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0,
    )
    hmtx = bytearray()
    hmtx += struct.pack(">Hh", ADV, 0)  # .notdef
    for b in boxes:
        hmtx += struct.pack(">Hh", ADV, b[0] if b != (0, 0, 0, 0) else 0)

    # cmap format 4
    mappings: dict[int, int] = {}
    for gi, codes in enumerate(CELL_CHARS, start=1):
        for code in codes:
            mappings[code] = gi
    segs: list[list[int]] = []
    for code in sorted(mappings):
        if segs and code == segs[-1][1] + 1 and mappings[code] - code == mappings[segs[-1][0]] - segs[-1][0]:
            segs[-1][1] = code
        else:
            segs.append([code, code])
    segs.append([0xFFFF, 0xFFFF])
    n = len(segs)
    es = int(math.floor(math.log2(n)))
    sr = 2 * (1 << es)
    rs = 2 * n - sr
    sub = struct.pack(">HHHHHHH", 4, 16 + 8 * n, 0, 2 * n, sr, es, rs)
    sub += b"".join(struct.pack(">H", s[1]) for s in segs)
    sub += struct.pack(">H", 0)
    sub += b"".join(struct.pack(">H", s[0]) for s in segs)
    delta = []
    for s in segs:
        if s[0] == 0xFFFF:
            delta.append(1)  # maps 0xFFFF -> glyph 0
        else:
            delta.append((mappings[s[0]] - s[0]) & 0xFFFF)
    sub += b"".join(struct.pack(">H", d) for d in delta)
    sub += b"\0\0" * n
    cmap = struct.pack(">HHHHI", 0, 1, 3, 1, 12) + sub

    names = {
        1: "DCS DED Matrix",
        2: "Regular",
        4: "DCS DED Matrix Regular",
        6: "DCSDEDMatrix-Regular",
    }
    recs = b""
    strs = b""
    for nid, text in sorted(names.items()):
        enc = text.encode("utf-16-be")
        recs += struct.pack(">HHHHHH", 3, 1, 0x0409, nid, len(enc), len(strs))
        strs += enc
    name = struct.pack(">HHH", 0, len(names), 6 + 12 * len(names)) + recs + strs
    post = struct.pack(">IIhhIIIII", 0x00030000, 0, 0, 0, 0, 0, 0, 0, 0)
    os2 = b"".join([
        struct.pack(">HhHHH", 4, 480, 400, 5, 0),
        struct.pack(">hhhhhhhhhh", 650, 650, 0, 0, 650, 600, 0, 0, 75, 350),
        struct.pack(">h", 0),
        bytes(10),
        struct.pack(">IIIII", 1, 0, 0, 0, int.from_bytes(b"GLPD", "big")),
        struct.pack(">HHH", 0x0040, 0x0020, 0x2195),
        struct.pack(">hhhHH", EM, 0, 0, EM, 0),
        struct.pack(">II", 0, 0),
        struct.pack(">hhHHH", 0, EM, 0x20, 0x20, 0),
    ])
    assert len(os2) == 96 and len(head) == 54 and len(maxp) == 32
    loca_tbl = b"".join(struct.pack(">I", o) for o in loca)

    tables = {
        b"OS/2": os2,
        b"cmap": cmap,
        b"glyf": pad4(bytes(glyf)),
        b"head": head,
        b"hhea": hhea,
        b"hmtx": bytes(hmtx),
        b"loca": loca_tbl,
        b"maxp": maxp,
        b"name": name,
        b"post": post,
    }
    order = sorted(tables)
    num_tables = len(order)
    es = int(math.floor(math.log2(num_tables)))
    sr = 16 * (1 << es)
    rs = num_tables * 16 - sr
    header = struct.pack(">IHHHH", 0x00010000, num_tables, sr, es, rs)
    offset = 12 + 16 * num_tables
    directory = b""
    body = b""
    head_off = 0
    for tag in order:
        data = tables[tag]
        directory += struct.pack(">4sIII", tag, checksum(data), offset, len(data))
        if tag == b"head":
            head_off = offset
        body += pad4(data)
        offset += len(pad4(data))
    font = bytearray(header + directory + body)
    adj = (0xB1B0AFBA - checksum(bytes(font))) & 0xFFFFFFFF
    struct.pack_into(">I", font, head_off + 8, adj)
    return bytes(font)


def ensure_ded_font(
    frontend_dir: str | Path = FRONTEND_DIR,
    dcs_install_dir: str | Path | None = None,
    atlas: str | Path | None = None,
) -> bool:
    """Generate ``DedMatrix.ttf`` once from the local DCS atlas if it is missing.

    Called automatically by ``F16CBackend`` on startup. The font is written into
    the aircraft's ``frontend/fonts/`` folder (a temp extraction folder in
    PyInstaller one-file builds) and is never shipped in the repository.

    Args:
        frontend_dir: Aircraft frontend folder served by the web app.
        dcs_install_dir: DCS install root from launcher preferences (optional).
        atlas: Explicit atlas path or DCS install root (optional).

    Returns:
        True when the font exists or was generated, False when the atlas could
        not be found (the frontend then falls back to a monospace font).
    """
    out = Path(frontend_dir) / "fonts" / "DedMatrix.ttf"
    try:
        if out.is_file() and out.stat().st_size >= FONT_MIN_SIZE:
            return True
    except OSError:
        pass

    try:
        source = resolve_atlas(atlas, dcs_install_dir)
    except FileNotFoundError as exc:
        logger.warning("F-16C DED font not generated: %s", exc)
        return False

    try:
        dots = extract_glyph_dots(read_atlas_bytes(source))
        font = build_ttf_bytes(dots)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(font)
    except (OSError, ValueError, struct.error):
        logger.exception("Failed to generate %s from %s", out, source.path)
        return False

    logger.info("Generated F-16C DED font %s (%d bytes) from %s", out, len(font), source.path)
    return True


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for manually rebuilding the font.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code (0 on success, 1 when the atlas is missing/broken).
    """
    parser = argparse.ArgumentParser(
        description="Build DedMatrix.ttf from the local DCS F-16C ded_font.dds (no third-party packages)."
    )
    parser.add_argument("out", nargs="?", default=str(DEFAULT_OUT), help="Output .ttf path")
    parser.add_argument("--atlas", default=None, help="Path to ded_font.dds or a DCS install root")
    parser.add_argument("--dcs-dir", default=None, help="DCS World install root to search")
    parser.add_argument("--dump", action="store_true", help="Print sample dot matrices after building")
    args = parser.parse_args(argv)

    try:
        source = resolve_atlas(args.atlas, args.dcs_dir)
    except FileNotFoundError as exc:
        parser.exit(1, f"error: {exc}\n")

    try:
        dots = extract_glyph_dots(read_atlas_bytes(source))
        font = build_ttf_bytes(dots)
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f"error: could not read {source.path}: {exc}\n")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(font)
    print(f"wrote {out_path} ({len(font)} bytes, {len(dots) + 1} glyphs) from {source.path}")

    if args.dump:
        for idx in (0, 7, 26, 36, 48, 51):
            d = set(dots[idx])
            print(idx, CELL_CHARS[idx])
            for gy in range(9):
                print("  " + "".join("#" if (gx, gy) in d else "." for gx in range(6)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
