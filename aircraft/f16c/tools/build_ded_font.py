"""Build a TrueType font from the DCS F-16C DED dot-matrix glyph atlas.

The DCS cockpit renders the DED with IndicationResources/Displays/ded_font.dds:
a 512x468 texture of 8 columns x 9 rows cells (64x52 px each).  Characters are
built on a 6 x 9 dot grid with a 4 px dot pitch, and the cockpit indicator
(DED_utilities.lua) places columns 8 units apart and rows 13 units apart, so
one dot pitch == one layout unit.

This script converts every lit dot into a vector rectangle and writes a plain
TTF (no fontTools needed) with:
    unitsPerEm = 13 units (one row pitch == 1em)
    advance    =  8 units (one column pitch)
    1 unit     = 64 font units
so CSS `font-size: <row pitch>` gives the exact cockpit proportions:
glyph = 6 x 9 units -> 0.692em tall, 0.75em wide (of the 8-unit advance).

Usage:
    python build_ded_font.py [out.ttf] [--atlas PATH_TO_ded_font.dds] [--dump]

When --atlas is omitted the script probes common DCS World install locations
(override with the DCS_F16C_ATLAS environment variable if yours differs).
Requires numpy and Pillow (developer-only dependencies, not needed at runtime).
"""
from __future__ import annotations

import argparse
import math
import os
import struct
import time
from pathlib import Path

import numpy as np
from PIL import Image

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "frontend" / "fonts" / "DedMatrix.ttf"
ATLAS_RELATIVE = Path("Mods/aircraft/F-16C/Cockpit/IndicationResources/Displays/ded_font.dds")
DEFAULT_DCS_ROOTS = (
    Path(r"C:\Program Files\Eagle Dynamics\DCS World"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\DCSWorld"),
    Path.home() / ".local/share/Steam/steamapps/common/DCSWorld",
)


def resolve_atlas(explicit: str | None) -> Path:
    """Return the path to the F-16C ``ded_font.dds`` atlas.

    Args:
        explicit: ``--atlas`` value, or ``None`` to probe known locations.

    Returns:
        Existing atlas path.

    Raises:
        FileNotFoundError: If no candidate exists (lists every probed path).
    """
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Atlas not found: {path}")
        return path

    env = os.environ.get("DCS_F16C_ATLAS")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env).expanduser())
    candidates.extend(root / ATLAS_RELATIVE for root in DEFAULT_DCS_ROOTS)
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    probed = "\n  - ".join(str(p) for p in candidates)
    raise FileNotFoundError(
        "Could not locate the DCS F-16C DED atlas. Pass --atlas or set DCS_F16C_ATLAS.\n"
        f"Probed:\n  - {probed}"
    )

CELL_W, CELL_H = 64, 52
ATLAS_COLS = 8
DOT = 4                      # dot pitch in texture pixels
U = 64                       # font units per layout unit (dot pitch)
EM = 13 * U                  # unitsPerEm = 13 units (row pitch)
ADV = 8 * U                  # advance width = 8 units (column pitch)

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


def load_glyph_dots(atlas_path: Path) -> list[list[tuple[int, int]]]:
    """Return, per glyph, the lit dot (col, row) positions in the 6x9 grid.

    Args:
        atlas_path: Path to the DCS ``ded_font.dds`` texture.

    Returns:
        List of 66 glyph dot lists in atlas cell order.
    """
    alpha = np.asarray(Image.open(atlas_path))[:, :, 3].astype(np.float64)
    glyphs = []
    for idx in range(len(CELL_CHARS)):
        r, c = divmod(idx, ATLAS_COLS)
        cell = alpha[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W]
        dots = []
        for gy in range(9):
            for gx in range(6):
                block = cell[8 + gy * DOT:8 + (gy + 1) * DOT, 20 + gx * DOT:20 + (gx + 1) * DOT]
                if block.mean() > 120:
                    dots.append((gx, gy))
        glyphs.append(dots)
    return glyphs


def glyph_contours(dots: list[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Merge horizontal dot runs into rectangles; each contour is clockwise."""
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
    if len(data) % 4:
        data = data + b"\0" * (4 - len(data) % 4)
    total = 0
    for (v,) in struct.iter_unpack(">I", data):
        total = (total + v) & 0xFFFFFFFF
    return total


def pad4(b: bytes) -> bytes:
    return b + b"\0" * ((4 - len(b) % 4) % 4)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build DedMatrix.ttf from DCS's F-16C DED atlas.")
    parser.add_argument("out", nargs="?", default=str(DEFAULT_OUT), help="Output .ttf path")
    parser.add_argument("--atlas", default=None, help="Path to DCS's ded_font.dds")
    parser.add_argument("--dump", action="store_true", help="Print sample dot matrices after building")
    args = parser.parse_args()
    out_path = Path(args.out)
    atlas_path = resolve_atlas(args.atlas)

    dots = load_glyph_dots(atlas_path)
    glyph_render = [(d, glyph_contours(d)) for d in dots]
    num_glyphs = len(dots) + 1  # glyph 0 = .notdef (empty)

    glyf = bytearray()
    loca = [0, 0]  # .notdef has zero length; glyf starts at offset 0
    boxes = []
    for d, contours in glyph_render:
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

    # --- tables ---------------------------------------------------------
    epoch = int(time.time()) + 2082844800  # seconds since 1904-01-01
    head_off = 0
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
    assert len(hhea) == 36, len(hhea)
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
    assert len(post) == 32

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
    assert len(os2) == 96, len(os2)
    assert len(head) == 54, len(head)
    assert len(maxp) == 32, len(maxp)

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
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(font))
    print(f"wrote {out_path} ({len(font)} bytes, {num_glyphs} glyphs, max points {max_pts}, max contours {max_contours})")

    if args.dump:
        for idx in (0, 7, 26, 36, 48, 51):
            d = set(dots[idx])
            print(idx, CELL_CHARS[idx])
            for gy in range(9):
                print("  " + "".join("#" if (gx, gy) in d else "." for gx in range(6)))


main()
