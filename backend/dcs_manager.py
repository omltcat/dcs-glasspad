"""Single point of access for all DCS World files managed by DCS GlassPad.

Aircraft modules under ``aircraft/<id>/`` never read or write external DCS
files directly. Instead, they supply declarative metadata (``DisplayExportSpec``,
``GamePatchSpec``, ``lua_dir``, and ``dcs_install_marker``) and this module
owns all mutations to:

- ``Saved Games/<DCS>/Scripts/Export.lua`` (single marked hook block)
- ``Saved Games/<DCS>/Scripts/dcs-glasspad/`` (core runner, config, ``lib/``,
  and ``modules/*.lua`` collected from registered aircraft)
- ``Saved Games/<DCS>/Config/MonitorSetup/*.lua`` (single outer GlassPad
  envelope containing clearly delimited per-module sections so multiple
  aircraft coexist safely and can be removed independently)
- ``Saved Games/<DCS>/Config/options.lua`` (Virtual Display resolution backup
  and restore)
- Aircraft-specific DCS install patch targets (applied/reverted byte-for-byte
  using each module's ``GamePatchSpec``)
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import time
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from backend.aircraft_base import (
    AircraftModule,
    DisplayLayoutContext,
    GamePatchSpec,
)
from backend.config import LUA_DIR, RuntimeSettings
from backend.registry import discover_aircraft, get_aircraft, list_aircraft
from backend.vdd_manager import (
    VddPlacement,
    disable_vdd_monitor,
    enable_vdd_monitor,
    install_vdd_driver,
    is_dcs_running,
    uninstall_vdd_driver,
)

# Delimiters placed around our hook inside Saved Games\...\Scripts\Export.lua.
EXPORT_START_MARKER = "-- >>> DCS-GLASSPAD EXPORT START >>>"
EXPORT_END_MARKER = "-- <<< DCS-GLASSPAD EXPORT END <<<"
EXPORT_HOOK_LINE = (
    "pcall(function() dofile(lfs.writedir()..[[Scripts\\dcs-glasspad\\dcs_glasspad_export.lua]]) end)"
)

EXPORT_SUBDIR = Path("Scripts") / "dcs-glasspad"
MONITOR_SETUP_DIR_REL = Path("Config") / "MonitorSetup"

# Outer envelope placed around all GlassPad viewport exports inside MonitorSetup.
DISPLAY_START_MARKER = "-- >>> DCS-GLASSPAD DISPLAY EXPORT START >>>"
DISPLAY_END_MARKER = "-- <<< DCS-GLASSPAD DISPLAY EXPORT END <<<"
DISPLAY_SHADOW_TAG = "-- [dcs-glasspad:shadow-copy]"
DISPLAY_VDD_TAG = "-- [dcs-glasspad:vdd-mode]"
DISPLAY_VDD_META_PREFIX = "-- [dcs-glasspad:vdd-rect:"
VDD_OPTIONS_BACKUP_REL = EXPORT_SUBDIR / "vdd_options_backup.json"

# Per-module delimiters nested inside the outer MonitorSetup envelope.
MODULE_DISPLAY_START_FMT = "-- >>> DCS-GLASSPAD MODULE:{aircraft_id} START >>>"
MODULE_DISPLAY_END_FMT = "-- <<< DCS-GLASSPAD MODULE:{aircraft_id} END <<<"

_DISPLAY_BLOCK_RE = re.compile(
    r"(?:\r?\n)?"
    + re.escape(DISPLAY_START_MARKER)
    + r".*?"
    + re.escape(DISPLAY_END_MARKER)
    + r"(?:\r?\n)?",
    re.DOTALL,
)

_MODULE_BLOCK_RE = re.compile(
    r"-- >>> DCS-GLASSPAD MODULE:([a-z0-9_]+) START >>>\r?\n(.*?)\r?\n-- <<< DCS-GLASSPAD MODULE:\1 END <<<",
    re.DOTALL,
)

_VDD_META_RE = re.compile(
    re.escape(DISPLAY_VDD_META_PREFIX) + r"(-?\d+),(-?\d+),(\d+),(\d+),(\d+),(\d+)," + r"([a-z]+)\]"
)

_EXPORT_BLOCK_RE = re.compile(
    r"(?:\r?\n)?"
    + re.escape(EXPORT_START_MARKER)
    + r".*?"
    + re.escape(EXPORT_END_MARKER)
    + r"(?:\r?\n)?",
    re.DOTALL,
)

_MULTI_MONITOR_RE = re.compile(r'\["multiMonitorSetup"\]\s*=\s*"([^"]+)"')

# Stock 1Camera.lua fallback used only if DCS install dir is not provided.
_FALLBACK_1CAMERA_LUA = """_  = function(p) return p; end;
name = _('1 Screen');
Description = 'One monitor configuration'
Viewports =
{
     Center =
     {
          x = 0;
          y = 0;
          width = screen.width;
          height = screen.height;
          viewDx = 0;
          viewDy = 0;
          aspect = screen.aspect;
     }
}
GU_MAIN_VIEWPORT = Viewports.Center
"""


@dataclass(frozen=True)
class DcsInstallStatus:
    """Snapshot of detected DCS paths and installed export/mode state for one aircraft."""

    saved_games_dir: Path | None
    dcs_install_dir: Path | None
    saved_games_valid: bool
    dcs_install_valid: bool
    export_files_present: bool
    export_hook_present: bool
    display_export_installed: bool
    game_patch_installed: bool
    active_mode: str  # "not_installed" | "none" | "display_export" | "game_patch" | "mixed"
    vdd_display_mode: bool = False


def _add_unique_dir(dirs: list[Path], candidate: Path | str | None) -> None:
    """Append an existing directory to ``dirs`` if not already present (case-insensitive on Windows)."""
    if not candidate:
        return
    try:
        path = Path(str(candidate).strip().strip('"')).expanduser()
        if not path.is_dir():
            return
        norm = os.path.normcase(str(path.resolve()))
    except OSError:
        return
    if all(os.path.normcase(str(existing.resolve())) != norm for existing in dirs):
        dirs.append(path)


def _get_windows_saved_games_root() -> Path | None:
    """Resolve the Windows KnownFolder path for ``Saved Games`` (handles redirected folders).

    Returns:
        Path to the user's ``Saved Games`` folder, or ``None`` if unavailable.
    """
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_SavedGames = {4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}
        fid = _GUID(
            0x4C5C32FF,
            0xBB9D,
            0x43B0,
            (ctypes.c_ubyte * 8)(0xB5, 0xB4, 0x2D, 0x72, 0xE5, 0x4E, 0xAA, 0xA4),
        )
        path_ptr = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(fid), 0, None, ctypes.byref(path_ptr)
        )
        if hr == 0 and path_ptr.value:
            resolved = Path(path_ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
            if resolved.is_dir():
                return resolved
    except Exception:
        pass
    fallback = Path.home() / "Saved Games"
    return fallback if fallback.is_dir() else None


def detect_saved_games_dirs() -> list[Path]:
    """Discover existing DCS ``Saved Games`` folders (e.g. ``DCS``, ``DCS.openbeta``).

    Returns:
        Deduplicated list of existing DCS Saved Games directories.
    """
    found: list[Path] = []
    roots: list[Path] = []
    known = _get_windows_saved_games_root()
    if known is not None:
        roots.append(known)
    home_sg = Path.home() / "Saved Games"
    if home_sg.is_dir() and home_sg not in roots:
        roots.append(home_sg)

    for root in roots:
        for name in ("DCS", "DCS.openbeta", "DCS.release"):
            _add_unique_dir(found, root / name)
        try:
            for child in sorted(root.iterdir()):
                if child.is_dir() and child.name.lower().startswith("dcs."):
                    _add_unique_dir(found, child)
        except OSError:
            pass
    return found


def _is_dcs_root(path: Path, marker: Path | None = None) -> bool:
    """Return True if ``path`` looks like a valid DCS World installation directory."""
    if marker is not None and (path / marker).is_file():
        return True
    return (path / "bin" / "DCS.exe").is_file() or (path / "bin-mt" / "DCS.exe").is_file()


def detect_dcs_install_dirs(aircraft_id: str | None = None) -> list[Path]:
    """Discover DCS World installation directories.

    When ``aircraft_id`` is provided, installs containing that aircraft's
    ``dcs_install_marker`` are sorted first.

    Args:
        aircraft_id: Optional registered aircraft ID to prioritize.

    Returns:
        Deduplicated list of candidate DCS World root directories.
    """
    marker: Path | None = None
    if aircraft_id:
        marker = get_aircraft(aircraft_id).metadata.dcs_install_marker

    candidates: list[Path] = []
    if sys.platform == "win32":
        import winreg

        for reg_path in (
            r"Software\Eagle Dynamics\DCS World OpenBeta",
            r"Software\Eagle Dynamics\DCS World",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
                    val, _ = winreg.QueryValueEx(key, "Path")
                    _add_unique_dir(candidates, val)
            except OSError:
                pass

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                steam_path, _ = winreg.QueryValueEx(key, "SteamPath")
                if steam_path:
                    _add_unique_dir(
                        candidates, Path(steam_path) / "steamapps" / "common" / "DCSWorld"
                    )
        except OSError:
            pass

    for drive in ("C", "D", "E", "F"):
        root = Path(f"{drive}:\\")
        if not root.exists():
            continue
        for rel in (
            r"Program Files\Eagle Dynamics\DCS World OpenBeta",
            r"Program Files\Eagle Dynamics\DCS World",
            r"Eagle Dynamics\DCS World OpenBeta",
            r"Eagle Dynamics\DCS World",
            r"DCS World\Beta",
            r"DCS World OpenBeta",
            r"DCS World",
        ):
            _add_unique_dir(candidates, root / rel)

    valid = [d for d in candidates if _is_dcs_root(d, marker)]
    valid.sort(
        key=lambda d: (
            0 if (marker is not None and (d / marker).is_file()) else 1,
            str(d).lower(),
        )
    )
    return valid


def short_sha256(path: Path) -> str:
    """Compute the first 12 lowercase hex characters of a file's SHA-256 digest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# Generic Game Patch manager (driven by each module's GamePatchSpec)
# ---------------------------------------------------------------------------


def _build_patch_block_re(spec: GamePatchSpec) -> re.Pattern[str]:
    """Compile a regex matching one aircraft's delimited game patch block."""
    return re.compile(
        r"(?:\r?\n)?"
        + re.escape(spec.start_marker)
        + r"(?:\r?\n"
        + re.escape(spec.no_eof_nl_tag)
        + r")?.*?"
        + re.escape(spec.end_marker)
        + r"(?:\r?\n)?",
        re.DOTALL,
    )


def _read_exact_text(path: Path) -> str:
    """Read raw file bytes via ISO-8859-1 so every byte round-trips losslessly."""
    return path.read_bytes().decode("latin-1")


def _write_exact_text(path: Path, text: str) -> None:
    """Write ISO-8859-1 decoded text back as exact raw bytes."""
    path.write_bytes(text.encode("latin-1"))


def _remove_patch_text(content: str, spec: GamePatchSpec) -> tuple[str, bool]:
    """Strip one module's delimited patch block from raw file text."""
    pattern = _build_patch_block_re(spec)
    match = pattern.search(content)
    if match is None:
        return content, False
    block = match.group(0)
    had_no_eof_nl = spec.no_eof_nl_tag in block
    prefix = content[: match.start()]
    suffix = content[match.end() :]

    if had_no_eof_nl and not suffix:
        return prefix, True
    if not suffix and prefix and not prefix.endswith("\n"):
        eol = "\r\n" if "\r\n" in content else "\n"
        return prefix + eol, True
    return prefix + suffix, True


def _add_patch_text(content: str, spec: GamePatchSpec) -> tuple[str, bool]:
    """Append one module's reversible Lua patch block to raw file text."""
    spec.validate_target(content)
    base_text, _ = _remove_patch_text(content, spec)
    eol = "\r\n" if "\r\n" in base_text else "\n"
    no_eof_nl = not base_text.endswith("\n")

    lines = spec.lua_block.replace("\r\n", "\n").rstrip("\n").split("\n")
    if no_eof_nl:
        lines.insert(1, spec.no_eof_nl_tag)

    patch_body = eol.join(lines)
    sep = eol if no_eof_nl else ""
    new_text = base_text + sep + patch_body
    return new_text, (new_text != content)


def get_patch_target_path(dcs_install_dir: Path | None, aircraft_id: str) -> Path | None:
    """Return the target game-patch file path for ``aircraft_id`` if present.

    Args:
        dcs_install_dir: DCS World root directory, or ``None``.
        aircraft_id: Registered aircraft ID.

    Returns:
        Absolute path to the patch target file, or ``None`` if unsupported or missing.
    """
    spec = get_aircraft(aircraft_id).metadata.game_patch
    if spec is None or dcs_install_dir is None:
        return None
    target = dcs_install_dir / spec.relative_path
    return target if target.is_file() else None


def is_game_patch_installed(dcs_install_dir: Path | None, aircraft_id: str) -> bool:
    """Return True if ``aircraft_id``'s game patch is currently applied.

    Args:
        dcs_install_dir: DCS World root directory, or ``None``.
        aircraft_id: Registered aircraft ID.

    Returns:
        True when both patch start and end markers exist in the target file.
    """
    spec = get_aircraft(aircraft_id).metadata.game_patch
    target = get_patch_target_path(dcs_install_dir, aircraft_id)
    if spec is None or target is None:
        return False
    text = _read_exact_text(target)
    return spec.start_marker in text and spec.end_marker in text


def apply_patch_direct(target_path: Path, aircraft_id: str) -> bool:
    """Apply ``aircraft_id``'s game patch directly without elevation.

    Args:
        target_path: Absolute path to the target DCS Lua file.
        aircraft_id: Registered aircraft ID owning the ``GamePatchSpec``.

    Returns:
        True if the file changed, False if it was already patched identically.

    Raises:
        ValueError: If the aircraft has no ``game_patch`` spec or target validation fails.
    """
    spec = get_aircraft(aircraft_id).metadata.game_patch
    if spec is None:
        raise ValueError(f"Aircraft {aircraft_id!r} does not define a game patch.")
    content = _read_exact_text(target_path)
    new_content, changed = _add_patch_text(content, spec)
    if changed:
        _write_exact_text(target_path, new_content)
    return changed


def remove_patch_direct(target_path: Path, aircraft_id: str) -> bool:
    """Remove ``aircraft_id``'s game patch directly without elevation.

    Args:
        target_path: Absolute path to the target DCS Lua file.
        aircraft_id: Registered aircraft ID owning the ``GamePatchSpec``.

    Returns:
        True if the patch block was removed, False if already unpatched.

    Raises:
        ValueError: If the aircraft has no ``game_patch`` spec.
    """
    spec = get_aircraft(aircraft_id).metadata.game_patch
    if spec is None:
        raise ValueError(f"Aircraft {aircraft_id!r} does not define a game patch.")
    content = _read_exact_text(target_path)
    new_content, changed = _remove_patch_text(content, spec)
    if changed:
        _write_exact_text(target_path, new_content)
    return changed


def _run_elevated_file_op(
    flag: str,
    target_path: Path,
    aircraft_id: str,
    expect_patched: bool,
) -> None:
    """Invoke our own exe/script via Windows UAC to patch or unpatch a protected DCS folder."""
    if sys.platform != "win32":
        raise PermissionError(f"Permission denied writing {target_path}")

    spec = get_aircraft(aircraft_id).metadata.game_patch
    if spec is None:
        raise ValueError(f"Aircraft {aircraft_id!r} does not define a game patch.")

    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = f'{flag} "{target_path}" --aircraft "{aircraft_id}"'
    else:
        entry = Path(__file__).resolve().parent.parent / "run_server.py"
        exe = sys.executable
        params = f'"{entry}" {flag} "{target_path}" --aircraft "{aircraft_id}"'

    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 0)
    if rc <= 32:
        raise PermissionError(
            f"Administrator permission was declined or failed when updating {target_path.name}."
        )

    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        try:
            text = _read_exact_text(target_path)
            has_patch = spec.start_marker in text and spec.end_marker in text
            if has_patch == expect_patched:
                return
        except OSError:
            pass
        time.sleep(0.2)

    raise PermissionError(f"Timed out waiting for elevated update to {target_path}.")


def patch_aircraft_files(dcs_install_dir: Path, aircraft_id: str) -> bool:
    """Patch ``aircraft_id``'s target DCS file, requesting UAC only if write-protected.

    Args:
        dcs_install_dir: DCS World root directory.
        aircraft_id: Registered aircraft ID.

    Returns:
        True if the file was modified, False if already patched.
    """
    target = get_patch_target_path(dcs_install_dir, aircraft_id)
    if target is None:
        raise ValueError(f"Patch target file for {aircraft_id!r} not found under {dcs_install_dir}.")
    if is_game_patch_installed(dcs_install_dir, aircraft_id):
        return False
    try:
        return apply_patch_direct(target, aircraft_id)
    except PermissionError:
        _run_elevated_file_op("--elevated-patch", target, aircraft_id, expect_patched=True)
        return True


def unpatch_aircraft_files(dcs_install_dir: Path | None, aircraft_id: str) -> bool:
    """Revert ``aircraft_id``'s target DCS file byte-for-byte, elevating only if needed.

    Args:
        dcs_install_dir: DCS World root directory (or ``None``).
        aircraft_id: Registered aircraft ID.

    Returns:
        True if the patch was removed, False if absent or not patched.
    """
    if dcs_install_dir is None:
        return False
    target = get_patch_target_path(dcs_install_dir, aircraft_id)
    if target is None or not is_game_patch_installed(dcs_install_dir, aircraft_id):
        return False
    try:
        return remove_patch_direct(target, aircraft_id)
    except PermissionError:
        _run_elevated_file_op("--elevated-unpatch", target, aircraft_id, expect_patched=False)
        return True


# ---------------------------------------------------------------------------
# Export.lua & Saved Games\Scripts\dcs-glasspad\ installer
# ---------------------------------------------------------------------------


def _strip_export_hooks(content: str) -> str:
    """Remove marked DCS GlassPad blocks and single-line ``dcs_glasspad_export.lua`` hooks."""
    cleaned = _EXPORT_BLOCK_RE.sub("", content)
    lines = cleaned.splitlines(keepends=True)
    kept = [ln for ln in lines if "dcs_glasspad_export.lua" not in ln.lower()]
    return "".join(kept)


def _collect_lua_module_sources(aircraft_ids: Sequence[str] | None = None) -> list[Path]:
    """Gather all ``*.lua`` export scripts from registered aircraft modules.

    Args:
        aircraft_ids: Optional subset of aircraft IDs. When omitted, collects
            scripts from all discovered aircraft modules.

    Returns:
        Sorted list of source Lua script paths.
    """
    modules = (
        [get_aircraft(aid) for aid in aircraft_ids]
        if aircraft_ids is not None
        else list_aircraft()
    )
    sources: list[Path] = []
    for mod in modules:
        lua_dir = mod.metadata.lua_dir
        if lua_dir.is_dir():
            sources.extend(sorted(lua_dir.glob("*.lua")))
    return sources


def is_export_installed(
    saved_games_dir: Path | None,
    aircraft_id: str | None = None,
) -> tuple[bool, bool]:
    """Check whether core export scripts, module Lua files, and ``Export.lua`` hook exist.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS`` (or variant).
        aircraft_id: Optional aircraft ID whose Lua script must be present.

    Returns:
        Tuple ``(files_present, hook_present)``.
    """
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return False, False

    dest_dir = saved_games_dir / EXPORT_SUBDIR
    expected: list[Path] = [Path("dcs_glasspad_export.lua")]
    lib_dir = LUA_DIR / "lib"
    if lib_dir.is_dir():
        for src in sorted(lib_dir.glob("*.lua")):
            expected.append(Path("lib") / src.name)

    module_sources = _collect_lua_module_sources([aircraft_id] if aircraft_id else None)
    for src in module_sources:
        expected.append(Path("modules") / src.name)

    files_present = all((dest_dir / rel).is_file() for rel in expected)

    export_lua = saved_games_dir / "Scripts" / "Export.lua"
    hook_present = False
    if export_lua.is_file():
        try:
            text = export_lua.read_text(encoding="utf-8", errors="replace")
            hook_present = (
                (EXPORT_START_MARKER in text and EXPORT_END_MARKER in text)
                or "dcs_glasspad_export.lua" in text.lower()
            )
        except OSError:
            hook_present = False
    return files_present, hook_present


def _render_lua_config(settings: RuntimeSettings) -> str:
    """Generate ``dcs_glasspad_config.lua`` synchronized with ``RuntimeSettings``."""
    template_path = LUA_DIR / "dcs_glasspad_config.lua"
    if template_path.is_file():
        text = template_path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r'(send_host\s*=\s*)"[^"]*"', rf'\1"{settings.dcs_recv_host}"', text)
        text = re.sub(r"(send_port\s*=\s*)\d+", rf"\g<1>{settings.dcs_recv_port}", text)
        text = re.sub(r'(recv_host\s*=\s*)"[^"]*"', rf'\1"{settings.dcs_send_host}"', text)
        text = re.sub(r"(recv_port\s*=\s*)\d+", rf"\g<1>{settings.dcs_send_port}", text)
        return text
    return (
        "return {\n"
        f'    send_host = "{settings.dcs_recv_host}",\n'
        f"    send_port = {settings.dcs_recv_port},\n"
        f'    recv_host = "{settings.dcs_send_host}",\n'
        f"    recv_port = {settings.dcs_send_port},\n"
        "    poll_interval = 0.05,\n"
        "    heartbeat_interval = 1.0,\n"
        "}\n"
    )


def install_export_scripts(
    saved_games_dir: Path,
    settings: RuntimeSettings,
    aircraft_ids: Sequence[str] | None = None,
) -> list[str]:
    """Install core Lua runner, shared library, and aircraft module Lua scripts.

    Leaves unrelated files in ``Scripts/dcs-glasspad/`` (such as
    ``vdd_options_backup.json``) untouched.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        settings: Active UDP port settings to embed in ``dcs_glasspad_config.lua``.
        aircraft_ids: Optional subset of aircraft IDs whose Lua scripts to install
            (defaults to all discovered aircraft).

    Returns:
        Human-readable list of performed actions.
    """
    actions: list[str] = []
    dest_dir = saved_games_dir / EXPORT_SUBDIR
    dest_dir.mkdir(parents=True, exist_ok=True)

    src_export = LUA_DIR / "dcs_glasspad_export.lua"
    if not src_export.is_file():
        raise FileNotFoundError(f"Bundled export script not found: {src_export}")

    shutil.copy2(src_export, dest_dir / "dcs_glasspad_export.lua")
    (dest_dir / "dcs_glasspad_config.lua").write_text(_render_lua_config(settings), encoding="utf-8")

    src_lib = LUA_DIR / "lib"
    if not src_lib.is_dir():
        raise FileNotFoundError(f"Bundled export library folder not found: {src_lib}")
    dest_lib = dest_dir / "lib"
    if dest_lib.exists():
        shutil.rmtree(dest_lib)
    shutil.copytree(src_lib, dest_lib)

    dest_modules = dest_dir / "modules"
    if dest_modules.exists():
        shutil.rmtree(dest_modules)
    dest_modules.mkdir(parents=True, exist_ok=True)
    for src_mod in _collect_lua_module_sources(aircraft_ids):
        shutil.copy2(src_mod, dest_modules / src_mod.name)

    actions.append(f"Installed export scripts -> {dest_dir}")

    scripts_dir = saved_games_dir / "Scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    export_lua = scripts_dir / "Export.lua"
    existing = export_lua.read_text(encoding="utf-8", errors="replace") if export_lua.is_file() else ""
    eol = "\r\n" if "\r\n" in existing else "\n"
    cleaned = _strip_export_hooks(existing)

    if cleaned and not cleaned.endswith("\n"):
        cleaned += eol
    if cleaned.strip():
        cleaned += eol
    block = f"{EXPORT_START_MARKER}{eol}{EXPORT_HOOK_LINE}{eol}{EXPORT_END_MARKER}{eol}"
    export_lua.write_text(cleaned + block, encoding="utf-8")
    actions.append(f"Updated Export.lua hook -> {export_lua}")
    return actions


def uninstall_export_scripts(saved_games_dir: Path) -> list[str]:
    """Remove our hook from ``Export.lua`` and delete ``Scripts/dcs-glasspad/``."""
    actions: list[str] = []
    export_lua = saved_games_dir / "Scripts" / "Export.lua"
    if export_lua.is_file():
        original = export_lua.read_text(encoding="utf-8", errors="replace")
        cleaned = _strip_export_hooks(original)
        if cleaned != original:
            export_lua.write_text(cleaned, encoding="utf-8")
            actions.append(f"Removed hook from {export_lua}")

    dest_dir = saved_games_dir / EXPORT_SUBDIR
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
        actions.append(f"Removed {dest_dir}")
    return actions


# ---------------------------------------------------------------------------
# MonitorSetup single point of access (per-module delimited sections)
# ---------------------------------------------------------------------------


def get_active_monitor_setup_name(saved_games_dir: Path) -> str:
    """Read the active ``multiMonitorSetup`` profile name from ``Config/options.lua``."""
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return "1camera"
    try:
        text = options_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "1camera"
    match = _MULTI_MONITOR_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return "1camera"


def _find_lua_by_stem(folder: Path, stem: str) -> Path | None:
    """Find a ``.lua`` file inside ``folder`` matching ``stem`` case-insensitively."""
    if not folder.is_dir():
        return None
    target = stem.lower()
    try:
        for child in folder.iterdir():
            if child.is_file() and child.suffix.lower() == ".lua" and child.stem.lower() == target:
                return child
    except OSError:
        return None
    return None


def resolve_active_monitor_setup_file(
    saved_games_dir: Path,
    dcs_install_dir: Path | None = None,
) -> tuple[Path, Path | None]:
    """Resolve the target MonitorSetup file in ``Saved Games`` for the active profile."""
    profile_stem = get_active_monitor_setup_name(saved_games_dir)
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL

    sg_existing = _find_lua_by_stem(sg_mon_dir, profile_stem)
    if sg_existing is not None:
        return sg_existing, None

    if dcs_install_dir is not None:
        builtin_src = _find_lua_by_stem(dcs_install_dir / MONITOR_SETUP_DIR_REL, profile_stem)
        if builtin_src is not None:
            return sg_mon_dir / builtin_src.name, builtin_src

    if profile_stem.lower() == "1camera":
        return sg_mon_dir / "1Camera.lua", None

    return sg_mon_dir / f"{profile_stem}.lua", None


def _parse_display_export_envelope(
    text: str,
) -> tuple[bool, bool, VddPlacement | None, dict[str, str]]:
    """Extract envelope flags, saved VDD geometry, and per-module blocks from Lua text.

    Returns:
        Tuple ``(is_shadow, is_vdd, saved_vdd_placement, module_blocks)`` where
        ``module_blocks`` maps ``aircraft_id`` to the inner Lua lines between its
        ``MODULE:<id> START`` and ``END`` markers.
    """
    match = _DISPLAY_BLOCK_RE.search(text)
    if match is None:
        return False, False, None, {}

    block = match.group(0)
    is_shadow = DISPLAY_SHADOW_TAG in block
    is_vdd = DISPLAY_VDD_TAG in block

    vdd_placement: VddPlacement | None = None
    m_vdd = _VDD_META_RE.search(block)
    if m_vdd is not None:
        vdd_placement = VddPlacement(
            x=int(m_vdd.group(1)),
            y=int(m_vdd.group(2)),
            width=int(m_vdd.group(3)),
            height=int(m_vdd.group(4)),
            primary_width=int(m_vdd.group(5)),
            primary_height=int(m_vdd.group(6)),
            edge=m_vdd.group(7),
        )

    module_blocks: dict[str, str] = {}
    for m_mod in _MODULE_BLOCK_RE.finditer(block):
        module_blocks[m_mod.group(1)] = m_mod.group(2)
    return is_shadow, is_vdd, vdd_placement, module_blocks


def _render_module_viewports_lua(
    module: AircraftModule,
    ctx: DisplayLayoutContext,
    eol: str,
) -> str:
    """Render one aircraft module's MonitorSetup viewport statements.

    Calls ``spec.render_lua(ctx)`` when provided; otherwise emits clean
    side-by-side viewport assignments from ``spec.viewports``.
    """
    spec = module.metadata.display_export
    if spec is None or not spec.viewports:
        raise ValueError(f"Aircraft {module.metadata.aircraft_id!r} does not define display_export viewports.")

    if spec.render_lua is not None:
        lines = spec.render_lua(ctx)
        return eol.join(lines)

    count = len(spec.viewports)
    if ctx.vdd_placement is not None:
        vp = ctx.vdd_placement
        pw = int(vp.primary_width)
        ph = int(vp.primary_height)
        vx = int(vp.x)
        vy = int(vp.y)
        max_each_w = max(60, int(vp.width) // count)
        cur_x = vx
        assignments: list[str] = []
        max_x = pw
        max_y = ph
        for item in spec.viewports:
            w = min(int(item.vdd_width or ctx.vdd_width), max_each_w)
            h = min(int(item.vdd_height or ctx.vdd_height), max(40, int(vp.height)))
            assignments.append(f"        {item.lua_name} = {{ x = {cur_x}, y = {vy}, width = {w}, height = {h} }}")
            cur_x += w
            max_x = max(max_x, cur_x)
            max_y = max(max_y, vy + h)
        lines = [
            "do",
            f"    if screen and screen.width and screen.height and screen.width >= {max_x} and screen.height >= {max_y} then",
            *assignments,
            "    end",
            "end",
        ]
        return eol.join(lines)

    # Corner-overlay mode: stack viewports horizontally flush with the bottom-right
    # corner of Viewports.Center (or full screen if Center is absent).
    widths = [int(item.overlay_width or ctx.overlay_width) for item in spec.viewports]
    heights = [int(item.overlay_height or ctx.overlay_height) for item in spec.viewports]
    total_w = sum(widths)
    lines = [
        "do",
        "    local __main = (Viewports and Viewports.Center) or { x = 0, y = 0, width = screen.width, height = screen.height }",
    ]
    offset_from_right = total_w
    for item, w, h in zip(spec.viewports, widths, heights):
        lines.append(
            f"    {item.lua_name} = {{ x = __main.x + __main.width - {offset_from_right}, "
            f"y = __main.y + __main.height - {h}, width = {w}, height = {h} }}"
        )
        offset_from_right -= w
    lines.append("end")
    return eol.join(lines)


def _render_display_export_envelope(
    *,
    is_shadow: bool,
    vdd_placement: VddPlacement | None,
    module_blocks: dict[str, str],
    eol: str,
) -> str:
    """Assemble the complete outer GlassPad MonitorSetup block containing all active modules."""
    lines = [DISPLAY_START_MARKER]
    if is_shadow:
        lines.append(DISPLAY_SHADOW_TAG)
    if vdd_placement is not None:
        lines.append(DISPLAY_VDD_TAG)
        lines.append(
            f"{DISPLAY_VDD_META_PREFIX}{int(vdd_placement.x)},{int(vdd_placement.y)},"
            f"{int(vdd_placement.width)},{int(vdd_placement.height)},"
            f"{int(vdd_placement.primary_width)},{int(vdd_placement.primary_height)},"
            f"{vdd_placement.edge}]"
        )
        pw = int(vdd_placement.primary_width)
        ph = int(vdd_placement.primary_height)
        req_w = max(pw, int(vdd_placement.x) + int(vdd_placement.width))
        req_h = max(ph, int(vdd_placement.y) + int(vdd_placement.height))
        # Guard the shared Viewports.Center override so DCS launches safely if VDD is off.
        lines.extend(
            [
                "do",
                f"    if screen and screen.width and screen.height and screen.width >= {req_w} and screen.height >= {req_h} then",
                "        Viewports = Viewports or {}",
                "        Viewports.Center = {",
                "            x = 0,",
                "            y = 0,",
                f"            width = {pw},",
                f"            height = {ph},",
                "            viewDx = 0,",
                "            viewDy = 0,",
                f"            aspect = {pw} / {ph},",
                "        }",
                "        GU_MAIN_VIEWPORT = Viewports.Center",
                "        UIMainView = Viewports.Center",
                "    end",
                "end",
            ]
        )

    for aid in sorted(module_blocks):
        body = module_blocks[aid].strip("\r\n")
        lines.append(MODULE_DISPLAY_START_FMT.format(aircraft_id=aid))
        lines.append(body)
        lines.append(MODULE_DISPLAY_END_FMT.format(aircraft_id=aid))

    lines.append(DISPLAY_END_MARKER)
    return eol.join(lines) + eol


def get_installed_display_export_modules(saved_games_dir: Path | None) -> set[str]:
    """Return the set of aircraft IDs currently present inside MonitorSetup files."""
    installed: set[str] = set()
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return installed
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return installed
    try:
        for child in sg_mon_dir.iterdir():
            if not (child.is_file() and child.suffix.lower() == ".lua"):
                continue
            text = child.read_text(encoding="utf-8", errors="replace")
            _is_shadow, _is_vdd, _vdd, mods = _parse_display_export_envelope(text)
            installed.update(mods.keys())
    except OSError:
        pass
    return installed


def is_display_export_installed(
    saved_games_dir: Path | None,
    aircraft_id: str | None = None,
) -> bool:
    """Return True when MonitorSetup contains our Display Export block (optionally for one aircraft)."""
    modules = get_installed_display_export_modules(saved_games_dir)
    if aircraft_id is not None:
        return aircraft_id.strip().lower() in modules
    return bool(modules)


def is_vdd_display_export_installed(
    saved_games_dir: Path | None,
    aircraft_id: str | None = None,
) -> bool:
    """Return True when a MonitorSetup file has VDD-mode Display Export enabled."""
    if saved_games_dir is None or not saved_games_dir.is_dir():
        return False
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    if not sg_mon_dir.is_dir():
        return False
    try:
        for child in sg_mon_dir.iterdir():
            if not (child.is_file() and child.suffix.lower() == ".lua"):
                continue
            text = child.read_text(encoding="utf-8", errors="replace")
            _is_shadow, is_vdd, _vdd, mods = _parse_display_export_envelope(text)
            if not is_vdd:
                continue
            if aircraft_id is None or aircraft_id.strip().lower() in mods:
                return True
    except OSError:
        return False
    return False


def install_display_export(
    saved_games_dir: Path,
    dcs_install_dir: Path | None = None,
    *,
    aircraft_id: str,
    width: int | None = None,
    height: int | None = None,
    vdd_placement: VddPlacement | None = None,
) -> Path:
    """Insert or update one aircraft's viewport section inside the active MonitorSetup file.

    Preserves sections belonging to any other aircraft modules already present in
    the MonitorSetup file. If switching between corner-overlay and Virtual Display
    modes, any other registered modules sharing the file are re-rendered to match
    the new layout mode so the entire file stays consistent.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        dcs_install_dir: Optional DCS World installation directory (used to shadow-copy
            built-in presets like ``1Camera.lua`` into ``Saved Games``).
        aircraft_id: Registered aircraft ID whose section is being written.
        width: Optional width override per exported viewport.
        height: Optional height override per exported viewport.
        vdd_placement: Optional active Virtual Display geometry for off-screen mode.

    Returns:
        Path to the updated (or shadow-copied) MonitorSetup Lua file.
    """
    module = get_aircraft(aircraft_id)
    spec = module.metadata.display_export
    if spec is None:
        raise ValueError(f"Aircraft {aircraft_id!r} does not support Display Export.")

    if getattr(spec, "edge_plan", None) and vdd_placement is None:
        configure_edge(saved_games_dir, aircraft_id, True)
        return saved_games_dir / MONITOR_SETUP_DIR_REL / ("glasspad_" + aircraft_id + ".lua")

    target, builtin_src = resolve_active_monitor_setup_file(saved_games_dir, dcs_install_dir)
    # Dedicated profiles must remain reversible. Leave other modules on the original preset.
    if any(target.stem.lower() == "glasspad_" + aid and edge_layout(saved_games_dir, aid)
           for aid in discover_aircraft()):
        raise ValueError("Restore the dedicated display profile before editing another aircraft.")
    target.parent.mkdir(parents=True, exist_ok=True)

    is_shadow = False
    if target.is_file():
        base_text = target.read_text(encoding="utf-8", errors="replace")
        is_shadow, prev_is_vdd, _prev_vdd, existing_mods = _parse_display_export_envelope(base_text)
    elif builtin_src is not None and builtin_src.is_file():
        base_text = builtin_src.read_text(encoding="utf-8", errors="replace")
        is_shadow = True
        prev_is_vdd = False
        existing_mods = {}
    elif target.name.lower() == "1camera.lua":
        base_text = _FALLBACK_1CAMERA_LUA
        is_shadow = True
        prev_is_vdd = False
        existing_mods = {}
    else:
        raise FileNotFoundError(
            f"Active MonitorSetup file '{target.name}' was not found in Saved Games or DCS install."
        )

    eol = "\r\n" if "\r\n" in base_text else "\n"
    new_is_vdd = vdd_placement is not None
    registered = discover_aircraft()

    # Keep existing modules; re-render other registered modules if the file's VDD mode changed.
    updated_mods: dict[str, str] = {}
    for other_id, other_body in existing_mods.items():
        if other_id == module.metadata.aircraft_id:
            continue
        if prev_is_vdd != new_is_vdd and other_id in registered:
            other_mod = registered[other_id]
            other_spec = other_mod.metadata.display_export
            if other_spec is not None:
                other_ctx = DisplayLayoutContext(
                    vdd_placement=vdd_placement,
                    overlay_width=other_spec.default_overlay_width,
                    overlay_height=other_spec.default_overlay_height,
                    vdd_width=other_spec.default_vdd_width,
                    vdd_height=other_spec.default_vdd_height,
                )
                updated_mods[other_id] = _render_module_viewports_lua(other_mod, other_ctx, eol)
                continue
        updated_mods[other_id] = other_body

    ctx = DisplayLayoutContext(
        vdd_placement=vdd_placement,
        overlay_width=int(width if (width is not None and not new_is_vdd) else spec.default_overlay_width),
        overlay_height=int(height if (height is not None and not new_is_vdd) else spec.default_overlay_height),
        vdd_width=int(width if (width is not None and new_is_vdd) else spec.default_vdd_width),
        vdd_height=int(height if (height is not None and new_is_vdd) else spec.default_vdd_height),
    )
    updated_mods[module.metadata.aircraft_id] = _render_module_viewports_lua(module, ctx, eol)

    cleaned = _DISPLAY_BLOCK_RE.sub("", base_text)
    if cleaned and not cleaned.endswith("\n"):
        cleaned += eol
    if cleaned.strip():
        cleaned += eol

    envelope = _render_display_export_envelope(
        is_shadow=is_shadow,
        vdd_placement=vdd_placement,
        module_blocks=updated_mods,
        eol=eol,
    )
    target.write_text(cleaned + envelope, encoding="utf-8")
    return target


def uninstall_display_export(
    saved_games_dir: Path,
    *,
    aircraft_id: str | None = None,
) -> list[Path]:
    """Remove GlassPad's MonitorSetup section for one aircraft or all aircraft.

    Args:
        saved_games_dir: Path to ``Saved Games/DCS``.
        aircraft_id: When specified, removes only that aircraft's ``MODULE:<id>``
            section and preserves any other modules sharing the file. When ``None``,
            removes the entire GlassPad envelope (or deletes shadow copies).

    Returns:
        List of modified or deleted MonitorSetup file paths.
    """
    touched: list[Path] = []
    sg_mon_dir = saved_games_dir / MONITOR_SETUP_DIR_REL
    target_id = aircraft_id.strip().lower() if aircraft_id else None
    for aid, module in discover_aircraft().items():
        if target_id in (None, aid) and getattr(module.metadata.display_export, "edge_plan", None):
            if configure_edge(saved_games_dir, aid, False):
                touched.append(sg_mon_dir / ("glasspad_" + aid + ".lua"))

    if not sg_mon_dir.is_dir():
        return touched
    for child in list(sg_mon_dir.iterdir()):
        if not (child.is_file() and child.suffix.lower() == ".lua"):
            continue
        try:
            text = child.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        match = _DISPLAY_BLOCK_RE.search(text)
        if match is None:
            continue

        is_shadow, _is_vdd, vdd_placement, mods = _parse_display_export_envelope(text)
        if target_id is not None:
            if target_id not in mods:
                continue
            mods.pop(target_id, None)
            if mods:
                eol = "\r\n" if "\r\n" in text else "\n"
                cleaned = _DISPLAY_BLOCK_RE.sub("", text)
                if cleaned and not cleaned.endswith("\n"):
                    cleaned += eol
                if cleaned.strip():
                    cleaned += eol
                new_env = _render_display_export_envelope(
                    is_shadow=is_shadow,
                    vdd_placement=vdd_placement,
                    module_blocks=mods,
                    eol=eol,
                )
                child.write_text(cleaned + new_env, encoding="utf-8")
                touched.append(child)
                continue

        # Either removing everything or the last module was just removed.
        if is_shadow:
            child.unlink()
        else:
            cleaned = _DISPLAY_BLOCK_RE.sub("", text)
            child.write_text(cleaned, encoding="utf-8")
        touched.append(child)

    return touched


# ---------------------------------------------------------------------------
# Virtual Display options.lua backup / restore
# ---------------------------------------------------------------------------


def _find_graphics_block_span(text: str) -> tuple[int, int] | None:
    """Locate the inner character span ``(start, end)`` of ``["graphics"] = { ... }``."""
    match = re.search(r'\["graphics"\]\s*=\s*\{', text)
    if match is None:
        return None
    open_idx = match.end() - 1
    depth = 0
    for idx in range(open_idx, len(text)):
        ch = text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return open_idx + 1, idx
    return None


def read_graphics_options(saved_games_dir: Path) -> dict[str, Any]:
    """Read ``width``, ``height``, and ``fullScreen`` from ``Config/options.lua``."""
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return {}
    try:
        text = options_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    span = _find_graphics_block_span(text)
    if span is None:
        return {}
    block = text[span[0] : span[1]]
    out: dict[str, Any] = {}
    for key in ("width", "height"):
        m = re.search(rf'\["{key}"\]\s*=\s*(\d+)', block)
        if m:
            out[key] = int(m.group(1))
    m_fs = re.search(r'\["fullScreen"\]\s*=\s*(true|false)', block)
    if m_fs:
        out["fullScreen"] = m_fs.group(1) == "true"
    return out


def _write_graphics_options(saved_games_dir: Path, updates: dict[str, Any]) -> bool:
    """Surgically update only the specified keys inside ``["graphics"] = { ... }``."""
    options_path = saved_games_dir / "Config" / "options.lua"
    if not options_path.is_file():
        return False
    text = options_path.read_text(encoding="utf-8", errors="replace")
    span = _find_graphics_block_span(text)
    if span is None:
        return False

    start, end = span
    block = text[start:end]
    eol = "\r\n" if "\r\n" in text else "\n"
    new_block = block
    for key, val in updates.items():
        lua_val = ("true" if val else "false") if isinstance(val, bool) else str(int(val))
        pattern = re.compile(rf'(\["{re.escape(key)}"\]\s*=\s*)(?:\d+|true|false)')
        if pattern.search(new_block):
            new_block = pattern.sub(rf"\g<1>{lua_val}", new_block, count=1)
        else:
            sep = "" if new_block.endswith("\n") else eol
            new_block = new_block + f'{sep}\t\t["{key}"] = {lua_val},{eol}'

    if new_block == block:
        return False
    options_path.write_text(text[:start] + new_block + text[end:], encoding="utf-8")
    return True


def apply_vdd_graphics_options(
    saved_games_dir: Path,
    total_w: int,
    total_h: int,
    *,
    fallback_w: int | None = None,
    fallback_h: int | None = None,
) -> bool:
    """Back up original graphics options (once) and expand DCS canvas to cover VDD."""
    backup_path = saved_games_dir / VDD_OPTIONS_BACKUP_REL
    if not backup_path.is_file():
        original = read_graphics_options(saved_games_dir)
        if original:
            orig_w = int(original.get("width", 0))
            orig_h = int(original.get("height", 0))
            if (
                fallback_w is not None
                and fallback_h is not None
                and orig_w >= int(total_w)
                and orig_h >= int(total_h)
                and (int(fallback_w) < int(total_w) or int(fallback_h) < int(total_h))
            ):
                original["width"] = int(fallback_w)
                original["height"] = int(fallback_h)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path.write_text(json.dumps(original, indent=2), encoding="utf-8")
    return _write_graphics_options(
        saved_games_dir,
        {"width": int(total_w), "height": int(total_h), "fullScreen": False},
    )


def restore_vdd_graphics_options(saved_games_dir: Path) -> bool:
    """Restore original ``options.lua`` resolution/fullscreen from backup if present."""
    backup_path = saved_games_dir / VDD_OPTIONS_BACKUP_REL
    if not backup_path.is_file():
        return False
    try:
        saved = json.loads(backup_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        backup_path.unlink(missing_ok=True)
        return False
    updates = {k: v for k, v in saved.items() if k in ("width", "height", "fullScreen")}
    changed = _write_graphics_options(saved_games_dir, updates) if updates else False
    backup_path.unlink(missing_ok=True)
    return changed


# ---------------------------------------------------------------------------
# Status inspection, mode switching & full uninstall
# ---------------------------------------------------------------------------


def _cleanup_vdd_if_unused(saved_games_dir: Path, actions: list[str]) -> None:
    """Restore ``options.lua`` and turn off VDD only if no remaining module uses VDD."""
    if is_vdd_display_export_installed(saved_games_dir):
        return
    if restore_vdd_graphics_options(saved_games_dir):
        actions.append("Restored DCS options.lua resolution.")
    if is_dcs_running():
        actions.append("Skipped disabling Virtual Display because DCS is still running.")
    elif disable_vdd_monitor():
        actions.append("Disabled Virtual Display monitor.")


def inspect_dcs_status(
    saved_games_dir: Path | None,
    dcs_install_dir: Path | None,
    aircraft_id: str,
) -> DcsInstallStatus:
    """Inspect both DCS directories and summarize active mode for ``aircraft_id``.

    Args:
        saved_games_dir: Selected ``Saved Games/DCS`` directory (or ``None``).
        dcs_install_dir: Selected DCS World installation directory (or ``None``).
        aircraft_id: Registered aircraft ID.

    Returns:
        ``DcsInstallStatus`` snapshot describing installed components and mode.
    """
    module = get_aircraft(aircraft_id)
    sg_valid = saved_games_dir is not None and saved_games_dir.is_dir()
    dcs_valid = dcs_install_dir is not None and _is_dcs_root(
        dcs_install_dir, module.metadata.dcs_install_marker
    )
    if dcs_valid and module.metadata.dcs_install_marker is not None and dcs_install_dir is not None:
        dcs_valid = (dcs_install_dir / module.metadata.dcs_install_marker).is_file()

    export_files, export_hook = is_export_installed(
        saved_games_dir if sg_valid else None, aircraft_id=module.metadata.aircraft_id
    )
    display_on = is_display_export_installed(
        saved_games_dir if sg_valid else None, aircraft_id=module.metadata.aircraft_id
    )
    vdd_mode = is_vdd_display_export_installed(
        saved_games_dir if sg_valid else None, aircraft_id=module.metadata.aircraft_id
    )
    patch_on = is_game_patch_installed(dcs_install_dir, module.metadata.aircraft_id)

    if display_on and patch_on:
        active_mode = "mixed"
    elif patch_on:
        active_mode = "game_patch"
    elif display_on:
        active_mode = "display_export"
    elif export_files or export_hook:
        active_mode = "none"
    else:
        active_mode = "not_installed"

    return DcsInstallStatus(
        saved_games_dir=saved_games_dir,
        dcs_install_dir=dcs_install_dir,
        saved_games_valid=sg_valid,
        dcs_install_valid=dcs_valid,
        export_files_present=export_files,
        export_hook_present=export_hook,
        display_export_installed=display_on,
        game_patch_installed=patch_on,
        active_mode=active_mode,
        vdd_display_mode=vdd_mode,
    )


def apply_export_mode(
    mode: str,
    saved_games_dir: Path,
    dcs_install_dir: Path | None,
    settings: RuntimeSettings,
    *,
    aircraft_id: str,
    use_vdd: bool = False,
) -> list[str]:
    """Switch ``aircraft_id`` cleanly to ``none``, ``display_export``, or ``game_patch``.

    Installs/updates shared export scripts first, then modifies only
    ``aircraft_id``'s MonitorSetup section and game patch target so other
    aircraft configurations are never clobbered.

    Args:
        mode: Target mode supported by ``aircraft_id``.
        saved_games_dir: Valid ``Saved Games/DCS`` directory.
        dcs_install_dir: DCS World install directory (required for ``game_patch``).
        settings: Active runtime UDP settings for ``dcs_glasspad_config.lua``.
        aircraft_id: Registered aircraft ID to configure.
        use_vdd: When True in ``display_export`` mode, enables the Virtual Display
            Driver and exports this aircraft's viewports off-screen.

    Returns:
        Human-readable list of performed actions.

    Raises:
        ValueError: If ``mode`` is unsupported or required directories are missing.
        PermissionError: If patching/unpatching/VDD install fails due to permissions.
    """
    module = get_aircraft(aircraft_id)
    aid = module.metadata.aircraft_id
    if mode not in module.metadata.supported_modes:
        raise ValueError(
            f"Mode {mode!r} is not supported by {aid!r} "
            f"(supported: {', '.join(module.metadata.supported_modes)})."
        )
    if not saved_games_dir.is_dir():
        raise ValueError(f"Saved Games folder does not exist: {saved_games_dir}")

    if mode == "game_patch":
        target = get_patch_target_path(dcs_install_dir, aid)
        if target is None:
            raise ValueError(
                f"Valid DCS World install folder containing {module.metadata.display_name} "
                "is required for Game Patch."
            )

    actions: list[str] = []
    dedicated = getattr(module.metadata.display_export, "edge_plan", None)
    if dedicated and is_dcs_running() and (mode == "display_export" or edge_layout(saved_games_dir, aid)):
        raise ValueError("Close DCS before changing GlassPad viewports.")
    if not dedicated and mode == "display_export" and any(
        get_active_monitor_setup_name(saved_games_dir).lower() == "glasspad_" + other
        and edge_layout(saved_games_dir, other) for other in discover_aircraft()
    ):
        raise ValueError("Restore the dedicated display profile before applying another display export.")
    if dedicated and mode == "display_export":
        use_vdd = False
        if is_vdd_display_export_installed(saved_games_dir):
            raise ValueError("Disable the existing Virtual Display export before enabling a dedicated profile.")
    actions.extend(install_export_scripts(saved_games_dir, settings))

    if mode == "none":
        for p in uninstall_display_export(saved_games_dir, aircraft_id=aid):
            actions.append(f"Removed Display Export ({aid}) -> {p}")
        if not dedicated:
            _cleanup_vdd_if_unused(saved_games_dir, actions)
        if unpatch_aircraft_files(dcs_install_dir, aid):
            actions.append(f"Removed Game Patch ({aid})")

    elif mode == "display_export":
        spec = module.metadata.display_export
        if spec is None:
            raise ValueError(f"Aircraft {aid!r} has no display_export spec.")
        if unpatch_aircraft_files(dcs_install_dir, aid):
            actions.append(f"Removed Game Patch ({aid})")
        if use_vdd:
            actions.extend(install_vdd_driver(strip_height=settings.vdd_strip_height))
            placement = enable_vdd_monitor(strip_height=settings.vdd_strip_height)
            actions.append(
                f"Enabled Virtual Display ({placement.width}x{placement.height} {placement.edge} primary "
                f"at {placement.x},{placement.y})"
            )
            total_w = max(placement.primary_width, placement.x + placement.width)
            total_h = max(placement.primary_height, placement.y + placement.height)
            apply_vdd_graphics_options(
                saved_games_dir,
                total_w,
                total_h,
                fallback_w=placement.primary_width,
                fallback_h=placement.primary_height,
            )
            actions.append(f"Updated DCS options.lua -> {total_w}x{total_h} borderless")
            mon_path = install_display_export(
                saved_games_dir,
                dcs_install_dir,
                aircraft_id=aid,
                width=spec.default_vdd_width,
                height=spec.default_vdd_height,
                vdd_placement=placement,
            )
            actions.append(f"Installed Virtual Display Export ({aid}) -> {mon_path}")
        else:
            mon_path = install_display_export(
                saved_games_dir,
                dcs_install_dir,
                aircraft_id=aid,
                width=settings.display_export_width,
                height=settings.display_export_height,
            )
            actions.append(f"Installed Display Export ({aid}) -> {mon_path}")
            if not dedicated:
                _cleanup_vdd_if_unused(saved_games_dir, actions)

    elif mode == "game_patch":
        for p in uninstall_display_export(saved_games_dir, aircraft_id=aid):
            actions.append(f"Removed Display Export ({aid}) -> {p}")
        _cleanup_vdd_if_unused(saved_games_dir, actions)
        assert dcs_install_dir is not None
        if patch_aircraft_files(dcs_install_dir, aid):
            actions.append(f"Applied Game Patch ({aid})")
        else:
            actions.append(f"Game Patch already active ({aid})")

    return actions


def uninstall_all(
    saved_games_dir: Path | None,
    dcs_install_dir: Path | None,
    *,
    remove_vdd_driver: bool = False,
) -> list[str]:
    """Remove all GlassPad exports, MonitorSetup sections, scripts, and game patches.

    Args:
        saved_games_dir: ``Saved Games/DCS`` directory (if selected).
        dcs_install_dir: DCS World install directory (if selected).
        remove_vdd_driver: When True, also removes ``Root\\MttVDD`` and ``C:\\VirtualDisplayDriver``.

    Returns:
        Human-readable list of performed actions.
    """
    actions: list[str] = []
    if saved_games_dir is not None and saved_games_dir.is_dir():
        for p in uninstall_display_export(saved_games_dir, aircraft_id=None):
            actions.append(f"Removed Display Export -> {p}")
        if restore_vdd_graphics_options(saved_games_dir):
            actions.append("Restored DCS options.lua resolution.")
        actions.extend(uninstall_export_scripts(saved_games_dir))

    if is_dcs_running():
        actions.append("Skipped disabling Virtual Display because DCS is still running.")
        if remove_vdd_driver:
            actions.append("Skipped removing Virtual Display Driver because DCS is still running.")
    else:
        if disable_vdd_monitor():
            actions.append("Disabled Virtual Display monitor.")
        if remove_vdd_driver:
            actions.extend(uninstall_vdd_driver())

    if dcs_install_dir is not None:
        for mod in list_aircraft():
            aid = mod.metadata.aircraft_id
            if mod.metadata.game_patch is not None and unpatch_aircraft_files(dcs_install_dir, aid):
                actions.append(f"Removed Game Patch ({aid})")

    if not actions:
        actions.append("Nothing installed to remove.")
    return actions


_edge_lock = threading.RLock()


def edge_layout(folder: Path, aid: str):
    """Read the geometry saved for one module's borderless window."""
    path = folder / EXPORT_SUBDIR / (aid + "_display.json")
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else None


def _edge_script(aid, cfg):
    body = get_aircraft(aid).metadata.display_export.edge_script(cfg)
    return _render_display_export_envelope(is_shadow=False, vdd_placement=None,
                                           module_blocks={aid: body}, eol="\n")


def edge_matches(folder, aid, expected):
    """Verify the selected profile and dimensions before capturing or moving a window."""
    profile = folder / MONITOR_SETUP_DIR_REL / ("glasspad_" + aid + ".lua")
    saved = edge_layout(folder, aid)
    return bool(saved and all(saved.get(k) == v for k, v in expected.items())
                and profile.is_file() and profile.read_text(encoding="utf8") == _edge_script(aid, saved))


def configure_edge(folder, aid, enable):
    with _edge_lock:
        return _configure_edge(folder, aid, enable)


def _configure_edge(folder: Path, aid: str, enable: bool):
    """Atomically install a dedicated off-desktop profile, or restore the four owned options."""
    spec = get_aircraft(aid).metadata.display_export
    profile_name = "glasspad_" + aid
    from backend.vdd_manager import enumerate_monitors

    backup = folder / EXPORT_SUBDIR / (aid + "_display.json")
    profile = folder / "Config/MonitorSetup" / (profile_name + ".lua")
    options = folder / "Config/options.lua"
    saved = edge_layout(folder, aid)
    if not enable and not saved:
        return []
    if saved and profile.exists() and profile.read_text(encoding="utf8") not in (
        _edge_script(aid, saved), spec.legacy_script(saved)
    ):
        raise ValueError("The dedicated display profile contains external changes. Back it up first.")
    if is_dcs_running():
        raise ValueError("Close DCS before changing GlassPad viewports.")
    source = options.read_bytes().decode("utf-8")
    span = _find_graphics_block_span(source)
    if not span:
        raise ValueError("DCS graphics options missing")
    start, end = span
    block = source[start:end]
    patterns = {key: re.compile(r'(\["' + key + r'"\]\s*=\s*)("[^"]*"|\d+|true|false)') for key in ("width", "height", "fullScreen", "multiMonitorSetup")}
    current = {}
    for key, pattern in patterns.items():
        match = pattern.search(block)
        if not match:
            raise ValueError(f"Missing DCS graphics option: {key}")
        current[key] = match[2]
    if enable:
        if not saved and (profile.exists() or current["multiMonitorSetup"].strip('"').lower() != "1camera"):
            raise ValueError("Select 1 Screen first and check for an existing GlassPad profile.")
        if saved and current["multiMonitorSetup"] != f'"{profile_name}"':
            raise ValueError("Display profile changed. Restore the previous GlassPad setup first.")
        saved = dict(original=saved["original"] if saved else current, **spec.edge_plan(enumerate_monitors()))
        width, height = saved["canvas"]
        new = dict(width=str(width), height=str(height), fullScreen="false",
                   multiMonitorSetup=f'"{profile_name}"')
        profile.parent.mkdir(parents=True, exist_ok=True)
        backup.parent.mkdir(parents=True, exist_ok=True)
        files = {backup: json.dumps(saved, indent=2), profile: _edge_script(aid, saved)}
    else:
        new = saved["original"] if current["multiMonitorSetup"] == f'"{profile_name}"' else current
        files = {}
    for key, pattern in patterns.items():
        block = pattern.sub(lambda match: match[1]+new[key], block, count=1)
    files[options] = source[:start]+block+source[end:]
    originals = {p: p.read_bytes() if p.exists() else None for p in files}
    try:
        for path, text in files.items():
            tmp = path.with_suffix(path.suffix+".glasspad-tmp")
            tmp.write_bytes(text.encode("utf-8"))
            tmp.replace(path)
    except OSError:
        for path, content in originals.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        raise
    if not enable:
        profile.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
    return ["GlassPad display export enabled." if enable else "GlassPad display settings restored."]
