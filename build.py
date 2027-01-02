"""Build script for packaging DCS GlassPad into a standalone release.

Produces:
- ``dist/<name>/<name>.exe`` (single-file executable built with PyInstaller)
- ``dist/<name>/config.ini`` (editable server host/port config)
- ``dist/<name>/README.md``, ``LICENSE``, and ``OFL.txt``
- ``dist/<name>/INSTALL_EN.md`` and ``INSTALL_CN.md`` (bilingual player guides)
- ``dist/<name>/DCS_Saved_Games/Scripts/dcs-glasspad/`` (export + config Lua scripts)
- ``dist/<name>/DCS_Saved_Games/ADD_TO_Export.lua.txt`` (snippet to append safely)
- ``dist/<name>.zip`` (optional release archive with files at the archive root)

Run with the ``dcs-web-export`` conda environment:
    python build.py
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent

# Required source assets verified before invoking PyInstaller.
REQUIRED_FILES = (
    PROJECT_ROOT / "run_server.py",
    PROJECT_ROOT / "config.ini",
    PROJECT_ROOT / "assets" / "logo.svg",
    PROJECT_ROOT / "assets" / "logo_transparent.svg",
    PROJECT_ROOT / "frontend" / "shared" / "base.css",
    PROJECT_ROOT / "frontend" / "shared" / "client.js",
    PROJECT_ROOT / "frontend" / "fonts" / "OFL.txt",
    PROJECT_ROOT / "lua" / "dcs_glasspad_export.lua",
    PROJECT_ROOT / "lua" / "dcs_glasspad_config.lua",
    PROJECT_ROOT / "lua" / "lib" / "common.lua",
    PROJECT_ROOT / "drivers" / "vdd" / "MttVDD.cat",
    PROJECT_ROOT / "drivers" / "vdd" / "MttVDD.dll",
    PROJECT_ROOT / "drivers" / "vdd" / "MttVDD.inf",
    PROJECT_ROOT / "drivers" / "vdd" / "vdd_settings.xml",
    PROJECT_ROOT / "drivers" / "vdd" / "LICENSE_VDD.txt",
    PROJECT_ROOT / "README.md",
    PROJECT_ROOT / "LICENSE",
    PROJECT_ROOT / "docs" / "INSTALL_EN.md",
    PROJECT_ROOT / "docs" / "INSTALL_CN.md",
)

# Uvicorn and WebSocket modules loaded dynamically at runtime.
# backend.* and aircraft.<id>.* submodules are discovered automatically below.
BASE_HIDDEN_IMPORTS = (
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.websockets_sansio_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "websockets.legacy",
    "websockets.legacy.server",
    "websockets.asyncio",
    "websockets.asyncio.server",
)


def discover_aircraft_ids(selected: list[str] | None = None) -> list[str]:
    """Discover aircraft package directories under ``aircraft/``.

    Args:
        selected: Optional explicit subset of aircraft IDs from ``--aircraft``.

    Returns:
        Sorted list of validated aircraft package directory names.

    Raises:
        FileNotFoundError: If an explicitly requested aircraft directory is missing.
        RuntimeError: If no aircraft modules exist at all.
    """
    aircraft_root = PROJECT_ROOT / "aircraft"
    if not aircraft_root.is_dir():
        raise RuntimeError(f"Aircraft directory not found: {aircraft_root}")

    available = sorted(
        child.name
        for child in aircraft_root.iterdir()
        if child.is_dir()
        and child.name.isidentifier()
        and not child.name.startswith("_")
        and (child / "__init__.py").is_file()
    )
    if not available:
        raise RuntimeError(f"No aircraft modules found under {aircraft_root}")

    if not selected:
        return available

    requested: list[str] = []
    for raw in selected:
        aid = raw.strip().lower()
        if aid not in available:
            raise FileNotFoundError(
                f"Requested aircraft {raw!r} not found. Available: {', '.join(available)}"
            )
        if aid not in requested:
            requested.append(aid)
    return requested


def collect_hidden_imports(aircraft_ids: list[str]) -> list[str]:
    """Collect dynamic imports for Uvicorn, WebSockets, ``backend.*``, and selected aircraft.

    Recurses into Python subpackages under each ``aircraft/<id>/`` (such as
    ``aircraft/<id>/backend/``) while skipping developer tools and asset folders.
    """
    excluded_dirs = {"tools", "frontend", "studio", "data", "lua", "__pycache__"}
    imports = list(BASE_HIDDEN_IMPORTS)
    backend_dir = PROJECT_ROOT / "backend"
    for py_file in sorted(backend_dir.glob("*.py")):
        if py_file.stem != "__init__":
            imports.append(f"backend.{py_file.stem}")

    def _walk_package(pkg_dir: Path, prefix: str) -> None:
        imports.append(prefix)
        for child in sorted(pkg_dir.iterdir()):
            if child.is_file() and child.suffix == ".py" and child.stem != "__init__":
                imports.append(f"{prefix}.{child.stem}")
            elif (
                child.is_dir()
                and child.name not in excluded_dirs
                and child.name.isidentifier()
                and (child / "__init__.py").is_file()
            ):
                _walk_package(child, f"{prefix}.{child.name}")

    imports.append("aircraft")
    for aid in aircraft_ids:
        _walk_package(PROJECT_ROOT / "aircraft" / aid, f"aircraft.{aid}")

    return imports

# Build-time or non-Windows modules that are not needed inside the server exe.
EXCLUDED_MODULES = (
    "lupa",
    "watchfiles",
    "uvloop",
    "zuvloop",
    "pytest",
)

# Snippet text written next to Scripts/ instead of shipping a file named Export.lua
# so users cannot accidentally overwrite their existing Export.lua hooks.
EXPORT_LUA_SNIPPET = """-- DCS GlassPad — Add this line to your Export.lua
--
-- [English]
-- 1. Copy the folder Scripts\\dcs-glasspad\\ into:
--      C:\\Users\\<YourName>\\Saved Games\\DCS\\Scripts\\
--    (or DCS.openbeta\\Scripts\\ if you use a separate Open Beta folder).
-- 2. Open Saved Games\\DCS\\Scripts\\Export.lua (create it if it doesn't exist).
-- 3. APPEND the last line of this file to the END of Export.lua.
--    Do NOT delete or overwrite existing lines for SRS, Tacview, WinWing, etc.!
--
-- [中文]
-- 1. 将 Scripts\\dcs-glasspad\\ 整个文件夹复制到：
--      C:\\Users\\<你的用户名>\\Saved Games\\DCS\\Scripts\\
--    （若使用独立 Open Beta 目录，则为 DCS.openbeta\\Scripts\\）。
-- 2. 打开 Saved Games\\DCS\\Scripts\\Export.lua（如不存在请新建）。
-- 3. 将本文件的最后一行追加到 Export.lua 最末尾。
--    切勿删除或覆盖 SRS、Tacview、WinWing 等原有插件的导出行！

pcall(function() dofile(lfs.writedir()..[[Scripts\\dcs-glasspad\\dcs_glasspad_export.lua]]) end)
"""


def _parse_hex_color(raw: str | None) -> tuple[int, int, int, int] | None:
    """Parse an SVG ``#RGB`` / ``#RRGGBB`` / ``#RRGGBBAA`` hex fill color."""
    if not raw:
        return None
    s = raw.strip()
    if s.lower() == "none" or not s.startswith("#"):
        return None
    h = s[1:]
    if len(h) == 3:
        return (int(h[0] * 2, 16), int(h[1] * 2, 16), int(h[2] * 2, 16), 255)
    if len(h) == 6:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
    if len(h) == 8:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
    return None


def _collect_svg_rects(
    elem: ET.Element,
    inherited_fill: tuple[int, int, int, int] | None,
    out: list[tuple[float, float, float, float, float, float, tuple[int, int, int, int]]],
) -> None:
    """Recursively collect ``<rect>`` primitives and inherited group fill colors."""
    tag = elem.tag.split("}", 1)[-1]
    fill = _parse_hex_color(elem.attrib.get("fill"))
    active_fill = fill if fill is not None else inherited_fill

    if tag == "rect" and active_fill is not None:
        x = float(elem.attrib.get("x", 0.0))
        y = float(elem.attrib.get("y", 0.0))
        w = float(elem.attrib.get("width", 0.0))
        h = float(elem.attrib.get("height", 0.0))
        raw_rx = elem.attrib.get("rx")
        raw_ry = elem.attrib.get("ry")
        if raw_rx is None and raw_ry is None:
            rx = ry = 0.0
        elif raw_rx is None:
            rx = ry = float(raw_ry)
        elif raw_ry is None:
            rx = ry = float(raw_rx)
        else:
            rx, ry = float(raw_rx), float(raw_ry)
        rx = min(max(0.0, rx), w * 0.5)
        ry = min(max(0.0, ry), h * 0.5)
        if w > 0.0 and h > 0.0:
            out.append((x, y, w, h, rx, ry, active_fill))
        return

    for child in elem:
        _collect_svg_rects(child, active_fill, out)


def render_svg_to_rgba(svg_path: Path, size: int) -> bytes:
    """Rasterize a vector ``<rect>``-based SVG cleanly into a square RGBA bitmap.

    Uses analytical signed-distance-field (SDF) anti-aliasing for rounded corners
    and fast slice fills for solid interiors so icon generation needs zero
    external imaging libraries.

    Args:
        svg_path: Path to the source SVG file (e.g. ``assets/logo.svg``).
        size: Output width and height in pixels.

    Returns:
        Top-down raw RGBA buffer of length ``size * size * 4``.
    """
    root = ET.parse(svg_path).getroot()
    vb_raw = root.attrib.get("viewBox")
    if vb_raw:
        vb_x, vb_y, vb_w, vb_h = (float(p) for p in vb_raw.replace(",", " ").split())
    else:
        vb_x = vb_y = 0.0
        vb_w = float(root.attrib.get("width", size))
        vb_h = float(root.attrib.get("height", size))

    rects: list[tuple[float, float, float, float, float, float, tuple[int, int, int, int]]] = []
    _collect_svg_rects(root, None, rects)

    buf = bytearray(size * size * 4)
    scale_x = vb_w / size
    scale_y = vb_h / size
    aa_px = max(scale_x, scale_y)

    for rx0, ry0, rw, rh, rad_x, rad_y, (cr, cg, cb, ca) in rects:
        src_a = ca / 255.0
        rad = min(rad_x, rad_y)
        color_px = bytes((cr, cg, cb, ca))

        px_start = max(0, int(math.floor((rx0 - vb_x) / scale_x - 1.0)))
        px_end = min(size, int(math.ceil((rx0 + rw - vb_x) / scale_x + 1.0)))
        py_start = max(0, int(math.floor((ry0 - vb_y) / scale_y - 1.0)))
        py_end = min(size, int(math.ceil((ry0 + rh - vb_y) / scale_y + 1.0)))

        cx = rx0 + rw * 0.5
        cy = ry0 + rh * 0.5
        hx = rw * 0.5 - rad
        hy = rh * 0.5 - rad
        opaque_fast = ca == 255

        for py in range(py_start, py_end):
            sy = vb_y + (py + 0.5) * scale_y
            dy = abs(sy - cy)
            row_base = py * size * 4

            # Fast path: rows strictly inside the vertical straight segment (no corner rounding).
            in_straight_y = dy <= hy - aa_px
            if in_straight_y and opaque_fast:
                ix0 = max(px_start, int(math.ceil((rx0 - vb_x) / scale_x + 0.5)))
                ix1 = min(px_end, int(math.floor((rx0 + rw - vb_x) / scale_x - 0.5)))
                if ix1 > ix0:
                    fill_len = ix1 - ix0
                    buf[row_base + ix0 * 4 : row_base + ix1 * 4] = color_px * fill_len
                # Blend only left/right fringe columns.
                fringe = list(range(px_start, min(px_end, ix0))) + list(range(max(px_start, ix1), px_end))
            else:
                fringe = range(px_start, px_end)

            qy = max(dy - hy, 0.0)
            for px in fringe:
                sx = vb_x + (px + 0.5) * scale_x
                qx = max(abs(sx - cx) - hx, 0.0)
                if rad > 0.0:
                    dist = math.hypot(qx, qy) - rad
                else:
                    dist = max(abs(sx - cx) - rw * 0.5, dy - rh * 0.5)

                cov = 0.5 - dist / aa_px
                if cov <= 0.0:
                    continue
                if cov > 1.0:
                    cov = 1.0

                a = cov * src_a
                off = row_base + px * 4
                if a >= 0.999:
                    buf[off] = cr
                    buf[off + 1] = cg
                    buf[off + 2] = cb
                    buf[off + 3] = 255
                else:
                    dst_a = buf[off + 3] / 255.0
                    out_a = a + dst_a * (1.0 - a)
                    if out_a > 0.0:
                        inv = 1.0 / out_a
                        buf[off] = int(round((cr * a + buf[off] * dst_a * (1.0 - a)) * inv))
                        buf[off + 1] = int(round((cg * a + buf[off + 1] * dst_a * (1.0 - a)) * inv))
                        buf[off + 2] = int(round((cb * a + buf[off + 2] * dst_a * (1.0 - a)) * inv))
                        buf[off + 3] = int(round(out_a * 255.0))

    return bytes(buf)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Wrap a PNG chunk payload with big-endian length and CRC32 trailer."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_rgba_png(size: int, rgba: bytes) -> bytes:
    """Encode a square top-down 32-bit RGBA bitmap as a PNG byte string."""
    stride = size * 4
    rows = b"".join(b"\x00" + rgba[y * stride : (y + 1) * stride] for y in range(size))
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(rows, level=6))
        + _png_chunk(b"IEND", b"")
    )


def _encode_ico_dib(size: int, rgba: bytes) -> bytes:
    """Encode a square RGBA bitmap as a 32-bit bottom-up BMP/DIB frame for ``.ico`` files."""
    row_bytes = size * 4
    xor_mask = bytearray(size * row_bytes)
    and_stride = ((size + 31) // 32) * 4
    and_mask = bytearray(size * and_stride)

    for y in range(size):
        src_y = size - 1 - y
        s_row = src_y * row_bytes
        d_row = y * row_bytes
        for x in range(size):
            si = s_row + x * 4
            di = d_row + x * 4
            r, g, b, a = rgba[si], rgba[si + 1], rgba[si + 2], rgba[si + 3]
            xor_mask[di] = b
            xor_mask[di + 1] = g
            xor_mask[di + 2] = r
            xor_mask[di + 3] = a
            if a < 128:
                and_mask[y * and_stride + (x >> 3)] |= 0x80 >> (x & 7)

    bih = struct.pack(
        "<IiiHHIIiiII",
        40,
        size,
        size * 2,  # Height doubled to account for XOR + AND masks.
        1,
        32,
        0,
        len(xor_mask) + len(and_mask),
        0,
        0,
        0,
        0,
    )
    return bih + bytes(xor_mask) + bytes(and_mask)


def _build_windows_ico(frames_by_size: dict[int, bytes]) -> bytes:
    """Combine multiple square RGBA bitmaps into a multi-resolution Windows ``.ico``.

    Uses classic 32-bit BGRA DIB entries up to 64x64 (universally supported by
    Tkinter ``iconbitmap``, Explorer, and Taskbar) and compact PNG entries for
    128x128 and 256x256.
    """
    ordered = sorted(frames_by_size.items())
    header = struct.pack("<HHH", 0, 1, len(ordered))
    dir_entries: list[bytes] = []
    blobs: list[bytes] = []
    offset = 6 + 16 * len(ordered)

    for size, rgba in ordered:
        blob = _encode_rgba_png(size, rgba) if size >= 128 else _encode_ico_dib(size, rgba)
        dim_byte = 0 if size >= 256 else size
        dir_entries.append(
            struct.pack("<BBBBHHII", dim_byte, dim_byte, 0, 0, 1, 32, len(blob), offset)
        )
        blobs.append(blob)
        offset += len(blob)

    return header + b"".join(dir_entries) + b"".join(blobs)


def _write_if_changed(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` only when content differs, avoiding unnecessary lock errors."""
    if path.is_file():
        try:
            if path.read_bytes() == data:
                return
        except OSError:
            pass
    path.write_bytes(data)


def generate_icons(home_svg_path: Path, transparent_svg_path: Path) -> None:
    """Generate Windows ``.ico``, website favicons, and iPad/PWA PNG icons.

    Uses ``transparent_svg_path`` (tightly cropped, no background) for Windows
    executable/taskbar/window icons and browser favicons, and ``home_svg_path``
    (opaque ``#0E131C`` background) for iPad/tablet home screen icons.

    Args:
        home_svg_path: Opaque logo SVG used for iPad/tablet home screen icons.
        transparent_svg_path: Transparent logo SVG used for exe, taskbar, window, and favicons.
    """
    ico_sizes = (16, 24, 32, 48, 64, 128, 256)
    rendered_trans = {sz: render_svg_to_rgba(transparent_svg_path, sz) for sz in ico_sizes}
    ico_bytes = _build_windows_ico(rendered_trans)

    assets_ico = PROJECT_ROOT / "assets" / "logo_transparent.ico"
    frontend_ico = PROJECT_ROOT / "frontend" / "favicon.ico"
    icons_dir = PROJECT_ROOT / "frontend" / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    _write_if_changed(assets_ico, ico_bytes)
    _write_if_changed(frontend_ico, ico_bytes)
    _write_if_changed(icons_dir / "logo.svg", transparent_svg_path.read_bytes())

    for filename, sz in (("favicon-32.png", 32), ("favicon-64.png", 64)):
        _write_if_changed(icons_dir / filename, _encode_rgba_png(sz, rendered_trans[sz]))

    for filename, sz in (
        ("apple-touch-icon.png", 180),
        ("icon-192.png", 192),
        ("icon-512.png", 512),
    ):
        rgba = render_svg_to_rgba(home_svg_path, sz)
        _write_if_changed(icons_dir / filename, _encode_rgba_png(sz, rgba))

    print(
        f"Generated icons from {transparent_svg_path.name} + {home_svg_path.name} "
        f"-> {assets_ico}, {frontend_ico}, {icons_dir}"
    )


def validate_inputs(aircraft_ids: list[str] | None = None) -> list[str]:
    """Confirm PyInstaller is installed and all core + aircraft assets exist.

    Args:
        aircraft_ids: Optional explicit list of aircraft IDs to bundle.

    Returns:
        Validated list of aircraft IDs to include in the release.

    Raises:
        RuntimeError: If PyInstaller cannot be imported in the active interpreter.
        FileNotFoundError: If any required source file is missing.
    """
    try:
        import PyInstaller  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "PyInstaller is not installed in the current Python environment.\n"
            f"Install it with: {sys.executable} -m pip install pyinstaller"
        ) from exc

    resolved_ids = discover_aircraft_ids(aircraft_ids)
    missing = [path for path in REQUIRED_FILES if not path.exists()]
    for aid in resolved_ids:
        pkg_dir = PROJECT_ROOT / "aircraft" / aid
        for req in (pkg_dir / "__init__.py", pkg_dir / "frontend", pkg_dir / "lua"):
            if not req.exists():
                missing.append(req)
        if not list((pkg_dir / "lua").glob("*.lua")):
            missing.append(pkg_dir / "lua" / "*.lua")

    if missing:
        formatted = "\n  - ".join(str(p) for p in missing)
        raise FileNotFoundError(f"Missing required build inputs:\n  - {formatted}")
    return resolved_ids


def run_pyinstaller(name: str, work_root: Path, clean: bool, aircraft_ids: list[str]) -> Path:
    """Build the single-file executable with PyInstaller.

    Args:
        name: Base executable filename (without ``.exe`` on Windows).
        work_root: Temporary directory for PyInstaller spec, work, and dist output.
        clean: Whether to pass ``--clean`` to wipe PyInstaller's cache first.
        aircraft_ids: Aircraft module IDs to bundle inside the executable.

    Returns:
        Path to the generated executable binary.

    Raises:
        RuntimeError: If PyInstaller exits with a non-zero status or produces no binary.
    """
    pyi_dist = work_root / "pyinstaller_dist"
    pyi_work = work_root / "pyinstaller_work"
    pyi_dist.mkdir(parents=True, exist_ok=True)
    pyi_work.mkdir(parents=True, exist_ok=True)

    # PyInstaller uses ';' on Windows and ':' on POSIX to separate source and dest.
    sep = os.pathsep
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name",
        name,
        "--icon",
        str(PROJECT_ROOT / "assets" / "logo_transparent.ico"),
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        "--specpath",
        str(work_root),
        "--add-data",
        f"{PROJECT_ROOT / 'assets' / 'logo_transparent.ico'}{sep}assets",
        "--add-data",
        f"{PROJECT_ROOT / 'frontend'}{sep}frontend",
        "--add-data",
        f"{PROJECT_ROOT / 'lua'}{sep}lua",
        "--add-data",
        f"{PROJECT_ROOT / 'drivers' / 'vdd'}{sep}drivers/vdd",
    ]
    # Bundle only the named components. Presets, logs and development
    # executables from the build machine must stay out of releases.
    payload = PROJECT_ROOT / "assets" / "reshade"
    if (payload / "GlassPad.addon64").is_file():
        for filename in ("GlassPad.addon64", "dxgi.dll"):
            if (payload / filename).is_file():
                cmd.extend(["--add-data", f"{payload / filename}{sep}assets/reshade"])
    for aid in aircraft_ids:
        pkg_dir = PROJECT_ROOT / "aircraft" / aid
        for sub in ("data", "frontend", "lua"):
            sub_dir = pkg_dir / sub
            if sub_dir.is_dir():
                cmd.extend(["--add-data", f"{sub_dir}{sep}aircraft/{aid}/{sub}"])
    if clean:
        cmd.append("--clean")
    for mod in collect_hidden_imports(aircraft_ids):
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(PROJECT_ROOT / "run_server.py"))

    print("Running PyInstaller:")
    print("  " + " ".join(cmd))
    # Conda environments store OpenSSL/libffi/liblzma/libexpat DLLs under Library\bin.
    # Prepending that folder ensures PyInstaller bundles the matching DLLs even when
    # invoked via full python.exe path without running `conda activate` first.
    env = os.environ.copy()
    conda_bin = Path(sys.prefix) / "Library" / "bin"
    if conda_bin.exists():
        env["PATH"] = str(conda_bin) + os.pathsep + env.get("PATH", "")

    result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {result.returncode}")

    exe_name = f"{name}.exe" if os.name == "nt" else name
    exe_path = pyi_dist / exe_name
    if not exe_path.exists():
        raise RuntimeError(f"Expected executable not found after build: {exe_path}")
    return exe_path


def assemble_release(exe_path: Path, release_dir: Path, aircraft_ids: list[str]) -> None:
    """Populate the release directory with the exe, configs, Lua scripts, and guides.

    Args:
        exe_path: Path to the freshly built PyInstaller executable.
        release_dir: Target folder (recreated cleanly before copying).
        aircraft_ids: Aircraft module IDs whose Lua export scripts are copied.
    """
    if release_dir.exists():
        shutil.rmtree(release_dir)

    scripts_dir = release_dir / "DCS_Saved_Games" / "Scripts" / "dcs-glasspad"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(exe_path, release_dir / exe_path.name)
    shutil.copy2(PROJECT_ROOT / "config.ini", release_dir / "config.ini")
    shutil.copy2(PROJECT_ROOT / "README.md", release_dir / "README.md")
    shutil.copy2(PROJECT_ROOT / "LICENSE", release_dir / "LICENSE")
    shutil.copy2(PROJECT_ROOT / "frontend" / "fonts" / "OFL.txt", release_dir / "OFL.txt")
    shutil.copy2(PROJECT_ROOT / "docs" / "INSTALL_EN.md", release_dir / "INSTALL_EN.md")
    shutil.copy2(PROJECT_ROOT / "docs" / "INSTALL_CN.md", release_dir / "INSTALL_CN.md")

    if (PROJECT_ROOT / "assets" / "reshade" / "GlassPad.addon64").is_file():
        shutil.copy2(PROJECT_ROOT / "docs" / "RESHADE.md", release_dir / "RESHADE.md")
        shutil.copy2(PROJECT_ROOT / "native" / "reshade" / "LICENSE-ReShade.md", release_dir / "LICENSE-ReShade.md")

    # Copy the shared lua/ runner + lib/ and gather modules/*.lua from each bundled aircraft.
    shutil.copytree(PROJECT_ROOT / "lua", scripts_dir, dirs_exist_ok=True)
    modules_dest = scripts_dir / "modules"
    modules_dest.mkdir(parents=True, exist_ok=True)
    for aid in aircraft_ids:
        src_lua_dir = PROJECT_ROOT / "aircraft" / aid / "lua"
        if src_lua_dir.is_dir():
            for lua_file in sorted(src_lua_dir.glob("*.lua")):
                shutil.copy2(lua_file, modules_dest / lua_file.name)

    vdd_dest = release_dir / "drivers" / "vdd"
    vdd_dest.mkdir(parents=True, exist_ok=True)
    for src_file in sorted((PROJECT_ROOT / "drivers" / "vdd").iterdir()):
        if src_file.is_file():
            shutil.copy2(src_file, vdd_dest / src_file.name)

    snippet_path = release_dir / "DCS_Saved_Games" / "ADD_TO_Export.lua.txt"
    snippet_path.write_text(EXPORT_LUA_SNIPPET, encoding="utf-8")


def create_zip_archive(release_dir: Path, zip_path: Path) -> None:
    """Compress the contents of ``release_dir`` directly into the root of a zip archive.

    Args:
        release_dir: Folder whose contents will be archived.
        zip_path: Destination ``.zip`` file path.
    """
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(release_dir.rglob("*")):
            if file_path.is_file():
                arcname = file_path.relative_to(release_dir)
                zf.write(file_path, arcname=arcname.as_posix())


def _format_size(num_bytes: int) -> str:
    """Format a byte count into a compact human-readable string.

    Args:
        num_bytes: Size in bytes.

    Returns:
        Formatted string such as ``"18.42 MB"`` or ``"4.1 KB"``.
    """
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    if num_bytes >= 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes} B"


def print_summary(release_dir: Path, zip_path: Path | None) -> None:
    """Print the assembled release contents and archive size.

    Args:
        release_dir: Output release directory.
        zip_path: Path to the created ``.zip`` archive, or ``None`` if skipped.
    """
    print("\n" + "=" * 60)
    print("  Build Complete")
    print("=" * 60)
    print(f"  Release folder: {release_dir}")
    for file_path in sorted(release_dir.rglob("*")):
        if file_path.is_file():
            rel = file_path.relative_to(release_dir).as_posix()
            print(f"    - {rel} ({_format_size(file_path.stat().st_size)})")
    if zip_path is not None and zip_path.exists():
        print(f"  Zip archive   : {zip_path} ({_format_size(zip_path.stat().st_size)})")
    print("=" * 60)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options for the build script.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).

    Returns:
        Parsed CLI namespace.
    """
    parser = argparse.ArgumentParser(description="Build standalone DCS GlassPad release.")
    parser.add_argument(
        "--name",
        default="dcs-glasspad",
        help="Base name for the executable, release folder, and zip archive (default: dcs-glasspad).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "dist",
        help="Directory where the release folder and zip archive are created (default: dist).",
    )
    parser.add_argument(
        "--no-zip",
        action="store_true",
        help="Skip creating the .zip archive after assembling the release folder.",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="Reuse PyInstaller's build cache for faster iterative rebuilds.",
    )
    parser.add_argument(
        "--icons-only",
        action="store_true",
        help="Regenerate Windows, favicon, and iPad/PWA icons from assets/logo.svg without building the exe.",
    )
    parser.add_argument(
        "--aircraft",
        action="append",
        default=None,
        help="Bundle only the specified aircraft ID (repeatable; defaults to all under aircraft/).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Orchestrate validation, icon generation, PyInstaller build, release assembly, and zipping.

    Args:
        argv: Optional CLI argument list.

    Returns:
        Process exit code (0 on success, 1 on error).
    """
    args = parse_args(argv)
    try:
        logo_svg = PROJECT_ROOT / "assets" / "logo.svg"
        logo_transparent_svg = PROJECT_ROOT / "assets" / "logo_transparent.svg"
        if args.icons_only:
            if not logo_svg.is_file():
                raise FileNotFoundError(f"Logo SVG not found: {logo_svg}")
            if not logo_transparent_svg.is_file():
                raise FileNotFoundError(f"Transparent logo SVG not found: {logo_transparent_svg}")
            generate_icons(logo_svg, logo_transparent_svg)
            return 0

        aircraft_ids = validate_inputs(args.aircraft)
        generate_icons(logo_svg, logo_transparent_svg)
        work_root = PROJECT_ROOT / "build"
        output_dir = args.output_dir.resolve()
        release_dir = output_dir / args.name
        zip_path = None if args.no_zip else output_dir / f"{args.name}.zip"

        exe_path = run_pyinstaller(
            name=args.name,
            work_root=work_root,
            clean=not args.no_clean,
            aircraft_ids=aircraft_ids,
        )
        assemble_release(exe_path=exe_path, release_dir=release_dir, aircraft_ids=aircraft_ids)
        if zip_path is not None:
            create_zip_archive(release_dir=release_dir, zip_path=zip_path)

        print_summary(release_dir=release_dir, zip_path=zip_path)
        return 0
    except Exception as exc:
        print(f"\nBUILD FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
