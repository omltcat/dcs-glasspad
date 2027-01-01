"""Configuration constants, path resolution, and INI persistence for DCS GlassPad.

Contains only aircraft-agnostic core settings. Each aircraft keeps its own
device IDs, commands, data files, and frontend assets under ``aircraft/<id>/``.
"""

from __future__ import annotations

import configparser
import sys
from dataclasses import dataclass
from pathlib import Path


def get_bundle_dir() -> Path:
    """Return the root directory containing bundled read-only assets.

    In a PyInstaller ``--onefile`` executable, bundled assets (``frontend/``,
    ``lua/``, ``aircraft/``, and ``drivers/``) are extracted to ``sys._MEIPASS``.
    When running from source, this is the repository root.

    Returns:
        Absolute path to the bundled asset root directory.
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent.parent


def get_app_dir() -> Path:
    """Return the directory where the executable (or source repo) lives.

    External user-editable files such as ``config.ini`` and optional aircraft
    data overrides live here rather than inside PyInstaller's temp extraction folder.

    Returns:
        Absolute path to the application directory.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_aircraft_dir(aircraft_id: str) -> Path:
    """Return the bundled directory for one aircraft module (``aircraft/<id>/``).

    Args:
        aircraft_id: Canonical lowercase aircraft package ID.

    Returns:
        Absolute path to the aircraft directory inside ``BUNDLE_DIR``.
    """
    return BUNDLE_DIR / "aircraft" / aircraft_id


def resolve_aircraft_data_file(aircraft_id: str, filename: str) -> Path:
    """Locate an aircraft data file, preferring an external override next to the exe.

    Checks ``<app_dir>/aircraft/<id>/data/<filename>`` first, then falls back to
    the bundled ``<bundle_dir>/aircraft/<id>/data/<filename>``.

    Args:
        aircraft_id: Canonical lowercase aircraft package ID.
        filename: File name inside the aircraft's ``data/`` folder.

    Returns:
        Resolved path to the aircraft data file.
    """
    external = APP_DIR / "aircraft" / aircraft_id / "data" / filename
    if external.exists():
        return external
    return BUNDLE_DIR / "aircraft" / aircraft_id / "data" / filename


def _resolve_vdd_driver_dir(app_dir: Path, bundle_dir: Path) -> Path:
    """Locate the bundled Virtual Display Driver folder (prefers ``dist/<name>/drivers/vdd``).

    Args:
        app_dir: Directory containing the exe (or project root in dev mode).
        bundle_dir: Directory containing PyInstaller-bundled assets.

    Returns:
        Path to the directory containing ``MttVDD.inf`` and related driver files.
    """
    external = app_dir / "drivers" / "vdd"
    if (external / "MttVDD.inf").is_file():
        return external
    return bundle_dir / "drivers" / "vdd"


def _resolve_asset_file(filename: str, app_dir: Path, bundle_dir: Path) -> Path:
    """Locate an application asset file such as ``logo_transparent.ico`` in app or bundle dir.

    Args:
        filename: File name inside ``assets/``.
        app_dir: Directory containing the exe (or project root in dev mode).
        bundle_dir: Directory containing PyInstaller-bundled assets.

    Returns:
        Path to the resolved asset file.
    """
    external = app_dir / "assets" / filename
    if external.is_file():
        return external
    return bundle_dir / "assets" / filename


BUNDLE_DIR = get_bundle_dir()
APP_DIR = get_app_dir()
PROJECT_ROOT = APP_DIR
AIRCRAFT_DIR = BUNDLE_DIR / "aircraft"
LUA_DIR = BUNDLE_DIR / "lua"
VDD_DRIVER_DIR = _resolve_vdd_driver_dir(APP_DIR, BUNDLE_DIR)
FRONTEND_DIR = BUNDLE_DIR / "frontend"
APP_ICON_ICO = _resolve_asset_file("logo_transparent.ico", APP_DIR, BUNDLE_DIR)
APP_ICON_PNG = FRONTEND_DIR / "icons" / "favicon-64.png"
DEFAULT_CONFIG_PATH = APP_DIR / "config.ini"

# Built-in fallback defaults used when config.ini is absent or omits a key.
DEFAULT_HTTP_HOST = "0.0.0.0"
DEFAULT_HTTP_PORT = 8130
DEFAULT_DCS_RECV_HOST = "127.0.0.1"
DEFAULT_DCS_RECV_PORT = 26130
DEFAULT_DCS_SEND_HOST = "127.0.0.1"
DEFAULT_DCS_SEND_PORT = 26131
DEFAULT_DCS_TIMEOUT_SEC = 3.0
DEFAULT_DISPLAY_EXPORT_WIDTH = 120
DEFAULT_DISPLAY_EXPORT_HEIGHT = 80
DEFAULT_DISPLAY_EXPORT_POLL_MS = 500
DEFAULT_DISPLAY_EXPORT_SETTLE_MS = 80
DEFAULT_VDD_STRIP_HEIGHT = 512
DEFAULT_VDD_VIEWPORT_WIDTH = 720
DEFAULT_VDD_VIEWPORT_HEIGHT = 512
DEFAULT_LIVE_FEED_FPS = 15


def enable_high_dpi() -> None:
    """Enable Windows Per-Monitor DPI Awareness v2 before creating windows or capturing pixels.

    Falls back gracefully through earlier Windows DPI APIs and does nothing on
    non-Windows platforms.
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes

        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        import ctypes

        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


@dataclass(frozen=True)
class RuntimeSettings:
    """Network hosts, ports, timeout, default aircraft, and Display Export settings."""

    http_host: str = DEFAULT_HTTP_HOST
    http_port: int = DEFAULT_HTTP_PORT
    dcs_recv_host: str = DEFAULT_DCS_RECV_HOST
    dcs_recv_port: int = DEFAULT_DCS_RECV_PORT
    dcs_send_host: str = DEFAULT_DCS_SEND_HOST
    dcs_send_port: int = DEFAULT_DCS_SEND_PORT
    dcs_timeout_sec: float = DEFAULT_DCS_TIMEOUT_SEC
    dcs_saved_games_dir: str = ""
    display_export_enabled: bool | None = None
    display_export_width: int = DEFAULT_DISPLAY_EXPORT_WIDTH
    display_export_height: int = DEFAULT_DISPLAY_EXPORT_HEIGHT
    display_export_poll_ms: int = DEFAULT_DISPLAY_EXPORT_POLL_MS
    display_export_settle_ms: int = DEFAULT_DISPLAY_EXPORT_SETTLE_MS
    display_export_use_vdd: bool = False
    vdd_strip_height: int = DEFAULT_VDD_STRIP_HEIGHT
    display_export_live_feed: bool = False
    display_export_live_feed_fps: int = DEFAULT_LIVE_FEED_FPS
    default_aircraft: str = ""
    config_path: Path | None = None


@dataclass(frozen=True)
class UiPreferences:
    """User preferences persisted in ``config.ini`` under ``[ui]``, ``[aircraft]``, ``[paths]``, and ``[display_export]``."""

    language: str = "en"
    dcs_install_dir: str = ""
    dcs_saved_games_dir: str = ""
    selected_aircraft: str = ""
    use_virtual_display: bool = False
    vdd_auto_toggle: bool = True
    live_feed: bool = False


def load_ui_preferences(config_path: Path | None = None) -> UiPreferences:
    """Load launcher language, default aircraft, DCS directories, and Virtual Display options.

    Args:
        config_path: Optional explicit path to ``config.ini``; defaults to
            ``DEFAULT_CONFIG_PATH``.

    Returns:
        Populated ``UiPreferences`` instance (defaults if the file or keys are absent).
    """
    target = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
    if not target.exists():
        return UiPreferences()

    parser = configparser.ConfigParser()
    try:
        with target.open("r", encoding="utf-8-sig") as fh:
            parser.read_file(fh)
    except (OSError, configparser.Error):
        return UiPreferences()

    lang = parser.get("ui", "language", fallback="en").strip().lower()
    if lang not in ("en", "zh"):
        lang = "en"
    aircraft_id = parser.get("aircraft", "default", fallback="").strip().lower()
    install_dir = parser.get("paths", "dcs_install_dir", fallback="").strip()
    saved_games_dir = parser.get("paths", "dcs_saved_games_dir", fallback="").strip()
    try:
        use_vdd = parser.getboolean("display_export", "use_virtual_display", fallback=False)
    except ValueError:
        use_vdd = False
    try:
        vdd_auto_toggle = parser.getboolean("display_export", "vdd_auto_toggle", fallback=True)
    except ValueError:
        vdd_auto_toggle = True
    try:
        live_feed = parser.getboolean("display_export", "live_feed", fallback=False)
    except ValueError:
        live_feed = False
    return UiPreferences(
        language=lang,
        dcs_install_dir=install_dir,
        dcs_saved_games_dir=saved_games_dir,
        selected_aircraft=aircraft_id,
        use_virtual_display=use_vdd,
        vdd_auto_toggle=vdd_auto_toggle,
        live_feed=live_feed,
    )


def save_ui_preferences(prefs: UiPreferences, config_path: Path | None = None) -> Path:
    """Save launcher language, default aircraft, DCS paths, and Virtual Display options to ``config.ini``.

    Args:
        prefs: Preferences to persist.
        config_path: Optional explicit path to ``config.ini``; defaults to
            ``DEFAULT_CONFIG_PATH``.

    Returns:
        Resolved path of the written configuration file.
    """
    target = Path(config_path).resolve() if config_path is not None else DEFAULT_CONFIG_PATH
    parser = configparser.ConfigParser()
    if target.exists():
        try:
            with target.open("r", encoding="utf-8-sig") as fh:
                parser.read_file(fh)
        except (OSError, configparser.Error):
            parser = configparser.ConfigParser()

    if not parser.has_section("ui"):
        parser.add_section("ui")
    parser.set("ui", "language", prefs.language if prefs.language in ("en", "zh") else "en")

    if not parser.has_section("aircraft"):
        parser.add_section("aircraft")
    parser.set("aircraft", "default", prefs.selected_aircraft.strip().lower())

    if not parser.has_section("paths"):
        parser.add_section("paths")
    parser.set("paths", "dcs_install_dir", prefs.dcs_install_dir.strip())
    parser.set("paths", "dcs_saved_games_dir", prefs.dcs_saved_games_dir.strip())

    if not parser.has_section("display_export"):
        parser.add_section("display_export")
    parser.set("display_export", "use_virtual_display", "true" if prefs.use_virtual_display else "false")
    parser.set("display_export", "vdd_auto_toggle", "true" if prefs.vdd_auto_toggle else "false")
    parser.set("display_export", "live_feed", "true" if prefs.live_feed else "false")

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        parser.write(fh)
    return target


def _parse_port(parser: configparser.ConfigParser, section: str, option: str, fallback: int) -> int:
    """Read and validate a TCP/UDP port number from ``config.ini``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name (e.g. ``"server"`` or ``"dcs"``).
        option: Key name inside the section.
        fallback: Default port used if the option is missing.

    Returns:
        Validated port integer in the range 1..65535.

    Raises:
        ValueError: If the configured value is not an integer port in range.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid port for [{section}] {option}: {raw!r} (expected integer 1-65535)") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Invalid port for [{section}] {option}: {port} (must be between 1 and 65535)")
    return port


def _parse_positive_float(
    parser: configparser.ConfigParser, section: str, option: str, fallback: float
) -> float:
    """Read and validate a strictly positive float setting from ``config.ini``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default value used if the option is missing.

    Returns:
        Validated positive float value.

    Raises:
        ValueError: If the configured value cannot be parsed or is not > 0.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid number for [{section}] {option}: {raw!r} (expected positive number)") from exc
    if value <= 0:
        raise ValueError(f"Invalid value for [{section}] {option}: {value} (must be > 0)")
    return value


def _parse_host(parser: configparser.ConfigParser, section: str, option: str, fallback: str) -> str:
    """Read a host/IP string from ``config.ini``, falling back if empty.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default host string used if the option is missing or blank.

    Returns:
        Trimmed host or IP address string.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    return raw or fallback


def _parse_optional_bool(parser: configparser.ConfigParser, section: str, option: str) -> bool | None:
    """Read an optional boolean setting where ``"auto"`` or empty means ``None``.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.

    Returns:
        ``True``, ``False``, or ``None`` for automatic detection.

    Raises:
        ValueError: If the value is not a recognized boolean or ``"auto"``.
    """
    if not parser.has_option(section, option):
        return None
    raw = parser.get(section, option).strip().lower()
    if raw in ("", "auto"):
        return None
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(
        f"Invalid boolean for [{section}] {option}: {raw!r} (expected auto, true, or false)"
    )


def _parse_bounded_int(
    parser: configparser.ConfigParser,
    section: str,
    option: str,
    fallback: int,
    *,
    min_value: int,
    max_value: int | None = None,
) -> int:
    """Read and validate an integer setting within optional bounds.

    Args:
        parser: Loaded INI configuration parser.
        section: INI section name.
        option: Key name inside the section.
        fallback: Default integer used when the option is missing.
        min_value: Inclusive lower bound.
        max_value: Optional inclusive upper bound.

    Returns:
        Validated integer value.

    Raises:
        ValueError: If the value is not an integer or falls outside bounds.
    """
    if not parser.has_option(section, option):
        return fallback
    raw = parser.get(section, option).strip()
    try:
        val = int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for [{section}] {option}: {raw!r}") from exc
    if val < min_value or (max_value is not None and val > max_value):
        bound_desc = f"{min_value}-{max_value}" if max_value is not None else f">= {min_value}"
        raise ValueError(f"Invalid value for [{section}] {option}: {val} (expected {bound_desc})")
    return val


def load_runtime_settings(config_path: Path | None = None) -> RuntimeSettings:
    """Load server, DCS UDP, default aircraft, and Display Export settings from an INI file.

    When ``config_path`` is omitted, looks for ``DEFAULT_CONFIG_PATH`` next to
    the executable (or repo root). If that default file does not exist, built-in
    defaults are returned silently. Passing an explicit ``config_path`` that
    does not exist raises ``FileNotFoundError``.

    Args:
        config_path: Optional explicit path to a ``config.ini`` file.

    Returns:
        Populated ``RuntimeSettings`` instance.

    Raises:
        FileNotFoundError: If an explicitly requested ``config_path`` is missing.
        ValueError: If any port, timeout, or Display Export value in the INI file is invalid.
    """
    explicit = config_path is not None
    target = Path(config_path).resolve() if explicit else DEFAULT_CONFIG_PATH

    if not target.exists():
        if explicit:
            raise FileNotFoundError(f"Configuration file not found: {target}")
        return RuntimeSettings(config_path=None)

    parser = configparser.ConfigParser()
    # Use utf-8-sig so files edited and saved with a BOM in Windows Notepad load cleanly.
    with target.open("r", encoding="utf-8-sig") as fh:
        parser.read_file(fh)

    default_aircraft = parser.get("aircraft", "default", fallback="").strip().lower()
    use_vdd = bool(_parse_optional_bool(parser, "display_export", "use_virtual_display"))
    # Native (ReShade DX11) capture and window capture both work without a
    # virtual display, so the live feed no longer depends on ``use_vdd``.
    live_feed = bool(_parse_optional_bool(parser, "display_export", "live_feed"))

    return RuntimeSettings(
        http_host=_parse_host(parser, "server", "host", DEFAULT_HTTP_HOST),
        http_port=_parse_port(parser, "server", "port", DEFAULT_HTTP_PORT),
        dcs_recv_host=_parse_host(parser, "dcs", "recv_host", DEFAULT_DCS_RECV_HOST),
        dcs_recv_port=_parse_port(parser, "dcs", "recv_port", DEFAULT_DCS_RECV_PORT),
        dcs_send_host=_parse_host(parser, "dcs", "send_host", DEFAULT_DCS_SEND_HOST),
        dcs_send_port=_parse_port(parser, "dcs", "send_port", DEFAULT_DCS_SEND_PORT),
        dcs_timeout_sec=_parse_positive_float(parser, "dcs", "timeout_sec", DEFAULT_DCS_TIMEOUT_SEC),
        dcs_saved_games_dir=parser.get("paths", "dcs_saved_games_dir", fallback="").strip(),
        display_export_enabled=_parse_optional_bool(parser, "display_export", "enabled"),
        display_export_width=_parse_bounded_int(
            parser, "display_export", "width", DEFAULT_DISPLAY_EXPORT_WIDTH, min_value=60, max_value=1000
        ),
        display_export_height=_parse_bounded_int(
            parser, "display_export", "height", DEFAULT_DISPLAY_EXPORT_HEIGHT, min_value=40, max_value=1000
        ),
        display_export_poll_ms=_parse_bounded_int(
            parser, "display_export", "poll_ms", DEFAULT_DISPLAY_EXPORT_POLL_MS, min_value=100
        ),
        display_export_settle_ms=_parse_bounded_int(
            parser, "display_export", "settle_ms", DEFAULT_DISPLAY_EXPORT_SETTLE_MS, min_value=0
        ),
        display_export_use_vdd=use_vdd,
        vdd_strip_height=_parse_bounded_int(
            parser, "display_export", "vdd_height", DEFAULT_VDD_STRIP_HEIGHT, min_value=240, max_value=1080
        ),
        display_export_live_feed=live_feed,
        display_export_live_feed_fps=_parse_bounded_int(
            parser, "display_export", "live_feed_fps", DEFAULT_LIVE_FEED_FPS, min_value=1, max_value=60
        ),
        default_aircraft=default_aircraft,
        config_path=target,
    )


def _load_module_defaults() -> RuntimeSettings:
    """Load default settings on module import without crashing on bad CLI configs.

    Returns:
        Settings from ``DEFAULT_CONFIG_PATH`` if valid and present, else defaults.
    """
    try:
        return load_runtime_settings()
    except (OSError, ValueError, configparser.Error):
        return RuntimeSettings(config_path=None)


_ACTIVE_DEFAULTS = _load_module_defaults()

# Network configuration (UDP defaults to localhost between DCS Lua and Python).
DCS_HOST = _ACTIVE_DEFAULTS.dcs_recv_host
DCS_RECV_HOST = _ACTIVE_DEFAULTS.dcs_recv_host
DCS_RECV_PORT = _ACTIVE_DEFAULTS.dcs_recv_port
DCS_SEND_HOST = _ACTIVE_DEFAULTS.dcs_send_host
DCS_SEND_PORT = _ACTIVE_DEFAULTS.dcs_send_port

# HTTP/WebSocket server bind settings for LAN tablet/browser access.
HTTP_HOST = _ACTIVE_DEFAULTS.http_host
HTTP_PORT = _ACTIVE_DEFAULTS.http_port

# Seconds without a DCS packet before marking the live link disconnected.
DCS_TIMEOUT_SEC = _ACTIVE_DEFAULTS.dcs_timeout_sec
