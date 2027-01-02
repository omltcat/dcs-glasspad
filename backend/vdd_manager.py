"""Automated Windows Virtual Display Driver (MttVDD) manager.

Uses the bundled MIT-licensed, SignPath-signed ``VirtualDrivers/Virtual-Display-Driver``
package (``drivers/vdd/``) to manage **strictly one single wide virtual monitor**
matching the primary display's width (e.g. ``1920×512``, fallback ``1920×480``)
parked directly below the primary monitor to house all GlassPad exports:

- One-time driver installation / deduplication / removal uses Win32
  ``setupapi.dll`` + ``newdev.dll`` directly (elevating via UAC only once;
  no external ``nefcon`` or tray app required).
- Runtime spin-up, full-width sizing, below-primary positioning, and spin-down
  use Win32 ``EnumDisplaySettingsW`` + ``ChangeDisplaySettingsExW`` (with
  ``SetDisplayConfig`` fallback letting Windows pick real target timings) with
  zero UAC prompts after installation.
"""

from __future__ import annotations

import ctypes
import logging
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from backend.config import DEFAULT_VDD_STRIP_HEIGHT, VDD_DRIVER_DIR

logger = logging.getLogger(__name__)

# Paths and identifiers compiled into MttVDD.dll.
VDD_INSTALL_DIR = Path(r"C:\VirtualDisplayDriver")
VDD_REG_KEY = r"SOFTWARE\MikeTheTech\VirtualDisplayDriver"
VDD_HWID = "Root\\MttVDD"
VDD_PIPE_NAME = r"\\.\pipe\MTTVirtualDisplayPipe"
VDD_FILES = ("MttVDD.cat", "MttVDD.dll", "MttVDD.inf")

# Last-resort primary monitor geometry used only if Win32 returns no monitors.
_FALLBACK_PRIMARY_WIDTH = 1920
_FALLBACK_PRIMARY_HEIGHT = 1080

# Display device class GUID: {4D36E968-E325-11CE-BFC1-08002BE10318}
_DISPLAY_CLASS_GUID_PARTS = (
    0x4D36E968,
    0xE325,
    0x11CE,
    (0xBF, 0xC1, 0x08, 0x00, 0x2B, 0xE1, 0x03, 0x18),
)


@dataclass(frozen=True)
class MonitorInfo:
    """Geometry and ownership metadata for one active Windows monitor."""

    device_name: str
    x: int
    y: int
    width: int
    height: int
    is_primary: bool
    is_vdd: bool = False


@dataclass(frozen=True)
class VddPlacement:
    """Chosen position and mode for the virtual monitor relative to primary."""

    x: int
    y: int
    width: int
    height: int
    primary_width: int
    primary_height: int
    edge: str  # "below" | "right"


@dataclass(frozen=True)
class VddStatus:
    """Non-elevated runtime snapshot of Virtual Display Driver availability."""

    driver_installed: bool
    device_present: bool
    monitor_active: bool
    rect: tuple[int, int, int, int] | None  # (x, y, width, height)


# ---------------------------------------------------------------------------
# Pure XML, candidate-mode & placement helpers (safe to unit-test offline)
# ---------------------------------------------------------------------------


def get_vdd_candidate_modes(
    monitors: list[MonitorInfo],
    strip_height: int = DEFAULT_VDD_STRIP_HEIGHT,
) -> tuple[tuple[int, int], ...]:
    """Compute full-width strip resolutions matching the primary monitor's width.

    Returns the preferred ``(primary_w, strip_height)`` followed by the standard
    Windows-compatible fallback height ``(primary_w, 480)`` (deduplicated).

    Args:
        monitors: Currently active monitors (VDD monitors are ignored).
        strip_height: Desired virtual strip height in pixels.

    Returns:
        Ordered tuple of ``(width, height)`` candidate modes.
    """
    physical = [m for m in monitors if not m.is_vdd]
    # Guard against Windows Duplicate (1|2) mode temporarily marking every active
    # monitor as VDD before uncloning completes: prefer any non-empty monitor list
    # over the last-resort 1920 fallback.
    pool = physical if physical else monitors
    if pool:
        primary = next((m for m in pool if m.is_primary), pool[0])
        pw = max(640, int(primary.width))
    else:
        pw = _FALLBACK_PRIMARY_WIDTH

    h_pref = max(240, int(strip_height))
    modes: list[tuple[int, int]] = [(pw, h_pref)]
    if h_pref != 480:
        modes.append((pw, 480))
    return tuple(modes)


def get_primary_refresh_rate(monitors: list[MonitorInfo] | None = None) -> int:
    """Read the primary physical monitor's active refresh rate in Hz (fallback 60).

    Args:
        monitors: Optional pre-enumerated monitor list.

    Returns:
        Positive integer refresh rate in Hz (e.g. ``144``).
    """
    if sys.platform != "win32":
        return 60
    active = monitors if monitors is not None else enumerate_monitors()
    physical = [m for m in active if not m.is_vdd]
    if not physical:
        return 60
    primary = next((m for m in physical if m.is_primary), physical[0])
    dm = _DEVMODEW()
    dm.dmSize = ctypes.sizeof(_DEVMODEW)
    # ENUM_CURRENT_SETTINGS = -1 (0xFFFFFFFF)
    if ctypes.windll.user32.EnumDisplaySettingsW(primary.device_name, -1, ctypes.byref(dm)):
        hz = int(dm.dmDisplayFrequency)
        if hz >= 24:
            return hz
    return 60


def build_vdd_settings_xml(
    template_xml: str,
    modes: tuple[tuple[int, int], ...],
    count: int = 1,
    target_hz: int = 60,
) -> str:
    """Update ``vdd_settings.xml`` with full-width strip modes and matched refresh rate.

    Preserves existing ``<global><g_refresh_rate>`` entries and appends
    ``target_hz`` if not already listed so custom monitor rates (e.g. ``170`` or
    ``180`` Hz) are advertised as well.

    Args:
        template_xml: Base XML text from ``drivers/vdd/vdd_settings.xml``.
        modes: Ordered ``(width, height)`` resolutions to advertise.
        count: Number of virtual monitors (always 1 for GlassPad).
        target_hz: Preferred refresh rate matching the primary monitor.

    Returns:
        UTF-8 XML document ready to write to ``C:\\VirtualDisplayDriver\\vdd_settings.xml``.
    """
    root = ET.fromstring(template_xml)
    hz = max(24, int(target_hz))

    monitors_el = root.find("monitors")
    if monitors_el is None:
        monitors_el = ET.SubElement(root, "monitors")
    count_el = monitors_el.find("count")
    if count_el is None:
        count_el = ET.SubElement(monitors_el, "count")
    count_el.text = str(max(0, int(count)))

    global_el = root.find("global")
    if global_el is None:
        global_el = ET.SubElement(root, "global")
    existing_hz = {
        int(el.text.strip())
        for el in global_el.findall("g_refresh_rate")
        if el.text and el.text.strip().isdigit()
    }
    if hz not in existing_hz:
        g_el = ET.SubElement(global_el, "g_refresh_rate")
        g_el.text = str(hz)

    res_el = root.find("resolutions")
    if res_el is None:
        res_el = ET.SubElement(root, "resolutions")
    else:
        res_el.clear()
    for w, h in modes:
        item = ET.SubElement(res_el, "resolution")
        w_el = ET.SubElement(item, "width")
        w_el.text = str(int(w))
        h_el = ET.SubElement(item, "height")
        h_el.text = str(int(h))
        r_el = ET.SubElement(item, "refresh_rate")
        r_el.text = str(hz)

    # Keep manual resolution list authoritative and allow compact strip heights.
    auto_res = root.find("auto_resolutions")
    if auto_res is not None:
        enabled_el = auto_res.find("enabled")
        if enabled_el is not None:
            enabled_el.text = "false"
        filtering = auto_res.find("edid_mode_filtering")
        if filtering is not None:
            min_h = filtering.find("min_resolution_height")
            if min_h is not None:
                min_h.text = str(min(h for _, h in modes)) if modes else "240"

    # Ensure named pipe control stays enabled.
    logging_el = root.find("logging")
    if logging_el is not None:
        pipe_el = logging_el.find("SendLogsThroughPipe")
        if pipe_el is not None:
            pipe_el.text = "true"

    ET.indent(root, space="    ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _xml_has_modes(
    xml_path: Path,
    expected_modes: tuple[tuple[int, int], ...],
    target_hz: int = 60,
) -> bool:
    """Return True if ``vdd_settings.xml`` has ``count == 1``, all expected modes, and ``target_hz``."""
    if not xml_path.is_file():
        return False
    try:
        root = ET.fromstring(xml_path.read_text(encoding="utf-8", errors="replace"))
        if root.findtext("monitors/count") != "1":
            return False
        global_hz = {
            int(el.text.strip())
            for el in root.findall("global/g_refresh_rate")
            if el.text and el.text.strip().isdigit()
        }
        present_modes: set[tuple[int, int]] = set()
        mode_hz: dict[tuple[int, int], set[int]] = {}
        for r in root.findall("resolutions/resolution"):
            pair = (int(r.findtext("width") or 0), int(r.findtext("height") or 0))
            present_modes.add(pair)
            hz_txt = (r.findtext("refresh_rate") or "").strip()
            if hz_txt.isdigit():
                mode_hz.setdefault(pair, set()).add(int(hz_txt))
        hz = int(target_hz)
        for m in expected_modes:
            if m not in present_modes:
                return False
            if hz not in global_hz and hz not in mode_hz.get(m, set()):
                return False
        return True
    except Exception:
        return False


def _rects_overlap(
    ax: int,
    ay: int,
    aw: int,
    ah: int,
    bx: int,
    by: int,
    bw: int,
    bh: int,
) -> bool:
    """Return True when two axis-aligned rectangles intersect with positive area."""
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def compute_vdd_placement(
    monitors: list[MonitorInfo],
    vdd_w: int,
    vdd_h: int,
) -> VddPlacement:
    """Choose a collision-free virtual monitor position directly below or right of primary.

    Always returns non-negative coordinates relative to primary ``(0, 0)`` so DCS
    can keep ``Viewports.Center`` at ``(0, 0, primary_w, primary_h)`` and expand
    its total render canvas cleanly to cover the single wide strip.

    Args:
        monitors: Currently active monitors (any existing VDD monitor is ignored).
        vdd_w: Candidate virtual monitor width in pixels.
        vdd_h: Candidate virtual monitor height in pixels.

    Returns:
        Collision-free ``VddPlacement``.
    """
    physical = [m for m in monitors if not m.is_vdd]
    pool = physical if physical else monitors
    if not pool:
        return VddPlacement(
            0,
            _FALLBACK_PRIMARY_HEIGHT,
            vdd_w,
            vdd_h,
            _FALLBACK_PRIMARY_WIDTH,
            _FALLBACK_PRIMARY_HEIGHT,
            "below",
        )

    primary = next((m for m in pool if m.is_primary), pool[0])
    others = [m for m in pool if m is not primary]

    # Prefer placing directly below the primary monitor.
    cand_x, cand_y = primary.x, primary.y + primary.height
    if not any(_rects_overlap(cand_x, cand_y, vdd_w, vdd_h, m.x, m.y, m.width, m.height) for m in others):
        return VddPlacement(cand_x, cand_y, vdd_w, vdd_h, primary.width, primary.height, "below")

    # Otherwise try directly to the right of the primary monitor.
    cand_x, cand_y = primary.x + primary.width, primary.y
    if not any(_rects_overlap(cand_x, cand_y, vdd_w, vdd_h, m.x, m.y, m.width, m.height) for m in others):
        return VddPlacement(cand_x, cand_y, vdd_w, vdd_h, primary.width, primary.height, "right")

    # Fallback: slide down past any monitor overlapping the strip below primary.
    slide_y = primary.y + primary.height
    for _ in range(16):
        blockers = [
            m for m in others if _rects_overlap(primary.x, slide_y, vdd_w, vdd_h, m.x, m.y, m.width, m.height)
        ]
        if not blockers:
            return VddPlacement(primary.x, slide_y, vdd_w, vdd_h, primary.width, primary.height, "below")
        slide_y = max(m.y + m.height for m in blockers)

    slide_x = max(m.x + m.width for m in pool)
    return VddPlacement(slide_x, primary.y, vdd_w, vdd_h, primary.width, primary.height, "right")


# ---------------------------------------------------------------------------
# Win32 DisplayConfig, DEVMODEW & SetupAPI bindings (64-bit safe ctypes)
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", ctypes.c_long)]

    class _POINTL(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class _RATIONAL(ctypes.Structure):
        _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]

    class _REGION2D(ctypes.Structure):
        _fields_ = [("cx", ctypes.c_uint32), ("cy", ctypes.c_uint32)]

    class _PATH_SOURCE_INFO(ctypes.Structure):
        _fields_ = [
            ("adapterId", _LUID),
            ("id", ctypes.c_uint32),
            ("modeInfoIdx", ctypes.c_uint32),
            ("statusFlags", ctypes.c_uint32),
        ]

    class _PATH_TARGET_INFO(ctypes.Structure):
        _fields_ = [
            ("adapterId", _LUID),
            ("id", ctypes.c_uint32),
            ("modeInfoIdx", ctypes.c_uint32),
            ("outputTechnology", ctypes.c_uint32),
            ("rotation", ctypes.c_uint32),
            ("scaling", ctypes.c_uint32),
            ("refreshRate", _RATIONAL),
            ("scanLineOrdering", ctypes.c_uint32),
            ("targetAvailable", wintypes.BOOL),
            ("statusFlags", ctypes.c_uint32),
        ]

    class _PATH_INFO(ctypes.Structure):
        _fields_ = [
            ("sourceInfo", _PATH_SOURCE_INFO),
            ("targetInfo", _PATH_TARGET_INFO),
            ("flags", ctypes.c_uint32),
        ]

    class _VIDEO_SIGNAL_INFO(ctypes.Structure):
        _fields_ = [
            ("pixelRate", ctypes.c_uint64),
            ("hSyncFreq", _RATIONAL),
            ("vSyncFreq", _RATIONAL),
            ("activeSize", _REGION2D),
            ("totalSize", _REGION2D),
            ("videoStandard", ctypes.c_uint32),
            ("scanLineOrdering", ctypes.c_uint32),
        ]

    class _TARGET_MODE(ctypes.Structure):
        _fields_ = [("targetVideoSignalInfo", _VIDEO_SIGNAL_INFO)]

    class _SOURCE_MODE(ctypes.Structure):
        _fields_ = [
            ("width", ctypes.c_uint32),
            ("height", ctypes.c_uint32),
            ("pixelFormat", ctypes.c_uint32),
            ("position", _POINTL),
        ]

    class _MODE_INFO_UNION(ctypes.Union):
        _fields_ = [
            ("targetMode", _TARGET_MODE),
            ("sourceMode", _SOURCE_MODE),
        ]

    class _MODE_INFO(ctypes.Structure):
        _fields_ = [
            ("infoType", ctypes.c_uint32),
            ("id", ctypes.c_uint32),
            ("adapterId", _LUID),
            ("u", _MODE_INFO_UNION),
        ]

    class _DEVICE_INFO_HEADER(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_uint32),
            ("size", ctypes.c_uint32),
            ("adapterId", _LUID),
            ("id", ctypes.c_uint32),
        ]

    class _TARGET_DEVICE_NAME(ctypes.Structure):
        _fields_ = [
            ("header", _DEVICE_INFO_HEADER),
            ("flags", ctypes.c_uint32),
            ("outputTechnology", ctypes.c_uint32),
            ("edidManufactureId", ctypes.c_uint16),
            ("edidProductCodeId", ctypes.c_uint16),
            ("connectorInstance", ctypes.c_uint32),
            ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
            ("monitorDevicePath", ctypes.c_wchar * 128),
        ]

    class _SOURCE_DEVICE_NAME(ctypes.Structure):
        _fields_ = [
            ("header", _DEVICE_INFO_HEADER),
            ("viewGdiDeviceName", ctypes.c_wchar * 32),
        ]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    class _DEVMODEW(ctypes.Structure):
        _fields_ = [
            ("dmDeviceName", wintypes.WCHAR * 32),
            ("dmSpecVersion", wintypes.WORD),
            ("dmDriverVersion", wintypes.WORD),
            ("dmSize", wintypes.WORD),
            ("dmDriverExtra", wintypes.WORD),
            ("dmFields", wintypes.DWORD),
            ("dmPositionX", ctypes.c_long),
            ("dmPositionY", ctypes.c_long),
            ("dmDisplayOrientation", wintypes.DWORD),
            ("dmDisplayFixedOutput", wintypes.DWORD),
            ("dmColor", ctypes.c_short),
            ("dmDuplex", ctypes.c_short),
            ("dmYResolution", ctypes.c_short),
            ("dmTTOption", ctypes.c_short),
            ("dmCollate", ctypes.c_short),
            ("dmFormName", wintypes.WCHAR * 32),
            ("dmLogPixels", wintypes.WORD),
            ("dmBitsPerPel", wintypes.DWORD),
            ("dmPelsWidth", wintypes.DWORD),
            ("dmPelsHeight", wintypes.DWORD),
            ("dmDisplayFlags", wintypes.DWORD),
            ("dmDisplayFrequency", wintypes.DWORD),
            ("dmICMMethod", wintypes.DWORD),
            ("dmICMIntent", wintypes.DWORD),
            ("dmMediaType", wintypes.DWORD),
            ("dmDitherType", wintypes.DWORD),
            ("dmReserved1", wintypes.DWORD),
            ("dmReserved2", wintypes.DWORD),
            ("dmPanningWidth", wintypes.DWORD),
            ("dmPanningHeight", wintypes.DWORD),
        ]

    class _SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("ClassGuid", _GUID),
            ("DevInst", wintypes.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    class _SP_CLASSINSTALL_HEADER(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("InstallFunction", wintypes.DWORD),
        ]

    class _SP_PROPCHANGE_PARAMS(ctypes.Structure):
        _fields_ = [
            ("ClassInstallHeader", _SP_CLASSINSTALL_HEADER),
            ("StateChange", wintypes.DWORD),
            ("Scope", wintypes.DWORD),
            ("HwProfile", wintypes.DWORD),
        ]

    class _SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    _SEE_MASK_NOCLOSEPROCESS = 0x00000040
    _WAIT_OBJECT_0 = 0x00000000

    _QDC_ALL_PATHS = 0x00000001
    _QDC_ONLY_ACTIVE_PATHS = 0x00000002
    _DISPLAYCONFIG_PATH_ACTIVE = 0x00000001
    _DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE = 1
    _DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1
    _DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
    _DISPLAYCONFIG_PIXELFORMAT_32BPP = 4
    _DISPLAYCONFIG_PATH_MODE_IDX_INVALID = 0xFFFFFFFF

    _SDC_APPLY = 0x00000080
    _SDC_USE_SUPPLIED_DISPLAY_CONFIG = 0x00000020
    _SDC_ALLOW_CHANGES = 0x00000400
    _SDC_SAVE_TO_DATABASE = 0x00000200

    _DM_POSITION = 0x00000020
    _DM_PELSWIDTH = 0x00080000
    _DM_PELSHEIGHT = 0x00100000
    _DM_DISPLAYFREQUENCY = 0x00400000
    _CDS_UPDATEREGISTRY = 0x00000001
    _CDS_NORESET = 0x10000000

    _DIGCF_PRESENT = 0x00000002
    _SPDRP_HARDWAREID = 0x00000001
    _DICD_GENERATE_ID = 0x00000001
    _DIF_REMOVE = 0x00000005
    _DIF_PROPERTYCHANGE = 0x00000012
    _DIF_REGISTERDEVICE = 0x00000019
    _DICS_PROPCHANGE = 0x00000003
    _DICS_FLAG_GLOBAL = 0x00000001
    _INSTALLFLAG_FORCE = 0x00000001

    def _display_class_guid() -> _GUID:
        d1, d2, d3, d4 = _DISPLAY_CLASS_GUID_PARTS
        return _GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))


def _is_vdd_target_name(friendly: str, dev_path: str) -> bool:
    """Identify whether a DisplayConfig target belongs to ``MttVDD``."""
    combined = f"{friendly} {dev_path}".lower()
    return "mttvdd" in combined or "virtual display" in combined or "mtt1337" in combined


def _query_display_config(flags: int) -> tuple[list[_PATH_INFO], list[_MODE_INFO]]:
    """Query Windows DisplayConfig paths and modes safely on 64-bit Windows."""
    if sys.platform != "win32":
        return [], []
    user32 = ctypes.windll.user32
    path_count = ctypes.c_uint32(0)
    mode_count = ctypes.c_uint32(0)
    rc = user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(path_count), ctypes.byref(mode_count))
    if rc != 0:
        raise OSError(f"GetDisplayConfigBufferSizes failed with error {rc}")

    for _ in range(3):
        paths = (_PATH_INFO * path_count.value)()
        modes = (_MODE_INFO * mode_count.value)()
        rc = user32.QueryDisplayConfig(
            flags,
            ctypes.byref(path_count),
            paths,
            ctypes.byref(mode_count),
            modes,
            None,
        )
        if rc == 0:
            return list(paths[: path_count.value]), list(modes[: mode_count.value])
        if rc != 122:  # ERROR_INSUFFICIENT_BUFFER
            raise OSError(f"QueryDisplayConfig failed with error {rc}")
    raise OSError("QueryDisplayConfig repeatedly ran out of buffer space.")


def _get_target_names(adapter_id: _LUID, target_id: int) -> tuple[str, str]:
    """Fetch ``(friendly_name, device_path)`` for a DisplayConfig target."""
    req = _TARGET_DEVICE_NAME()
    req.header.type = _DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
    req.header.size = ctypes.sizeof(_TARGET_DEVICE_NAME)
    req.header.adapterId = adapter_id
    req.header.id = target_id
    if ctypes.windll.user32.DisplayConfigGetDeviceInfo(ctypes.byref(req)) != 0:
        return "", ""
    return req.monitorFriendlyDeviceName, req.monitorDevicePath


def _get_source_gdi_name(adapter_id: _LUID, source_id: int) -> str:
    """Fetch the GDI device name (e.g. ``\\\\.\\DISPLAY1``) for a DisplayConfig source."""
    req = _SOURCE_DEVICE_NAME()
    req.header.type = _DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
    req.header.size = ctypes.sizeof(_SOURCE_DEVICE_NAME)
    req.header.adapterId = adapter_id
    req.header.id = source_id
    if ctypes.windll.user32.DisplayConfigGetDeviceInfo(ctypes.byref(req)) != 0:
        return ""
    return req.viewGdiDeviceName


def _source_key(p: _PATH_INFO) -> tuple[int, int, int]:
    """Return a hashable key uniquely identifying a DisplayConfig source."""
    return (
        int(p.sourceInfo.adapterId.HighPart),
        int(p.sourceInfo.adapterId.LowPart),
        int(p.sourceInfo.id),
    )


def _get_active_physical_gdi_names() -> set[str]:
    """Return lowercase GDI device names for all active non-VDD targets."""
    names: set[str] = set()
    try:
        paths, _modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
    except OSError:
        return names
    for p in paths:
        friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
        if _is_vdd_target_name(friendly, dev_path):
            continue
        gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
        if gdi:
            names.add(gdi.lower())
    return names


def _unclone_vdd_if_duplicated() -> bool:
    """Surgically detach ``MttVDD`` if Windows mirrored it onto a physical display.

    Uses ``SetDisplayConfig`` with ``SDC_USE_SUPPLIED_DISPLAY_CONFIG`` passing the
    exact active ``physical_paths`` verbatim (stripping only cloned VDD paths).
    Unlike a global ``SDC_TOPOLOGY_EXTEND``, this preserves the user's physical
    monitor layout — keeping "Show only on 2" single-screen and keeping an
    intentional ``1|2`` laptop+external duplicate intact.

    Returns:
        ``True`` if a cloned VDD path was detected and detached.
    """
    if sys.platform != "win32":
        return False
    try:
        active_paths, active_modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
    except OSError:
        return False

    physical_sources: set[tuple[int, int, int]] = set()
    physical_gdis: set[str] = set()
    physical_paths: list[_PATH_INFO] = []
    vdd_paths: list[_PATH_INFO] = []

    for p in active_paths:
        friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
        gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
        if _is_vdd_target_name(friendly, dev_path):
            vdd_paths.append(p)
        else:
            physical_paths.append(p)
            physical_sources.add(_source_key(p))
            if gdi:
                physical_gdis.add(gdi.lower())

    def _is_cloned(p: _PATH_INFO) -> bool:
        gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
        return _source_key(p) in physical_sources or (bool(gdi) and gdi.lower() in physical_gdis)

    if not physical_paths or not any(_is_cloned(p) for p in vdd_paths):
        return False

    logger.info("Detected MttVDD cloned onto a physical display; detaching only the cloned VDD path.")
    p_arr = (_PATH_INFO * len(physical_paths))(*physical_paths)
    m_arr = (_MODE_INFO * len(active_modes))(*active_modes)
    flags = _SDC_APPLY | _SDC_USE_SUPPLIED_DISPLAY_CONFIG | _SDC_ALLOW_CHANGES | _SDC_SAVE_TO_DATABASE
    ctypes.windll.user32.SetDisplayConfig(
        len(physical_paths), p_arr, len(active_modes), m_arr, flags
    )
    time.sleep(0.45)
    return True


def _find_vdd_gdi_devices() -> list[tuple[str, _PATH_INFO]]:
    """Return available ``(gdi_name, path_info)`` entries belonging to ``MttVDD``.

    Prefers paths backed by the virtual adapter's own source and never exposes a
    GDI device name that currently belongs to an active physical monitor (e.g.
    during Windows Duplicate ``1|2`` clone mode).
    """
    physical_gdis = _get_active_physical_gdi_names()
    candidates: list[tuple[int, str, _PATH_INFO]] = []
    seen_targets: set[tuple[int, int, int]] = set()
    try:
        all_paths, _modes = _query_display_config(_QDC_ALL_PATHS)
    except OSError:
        return []
    for p in all_paths:
        if not p.targetInfo.targetAvailable:
            continue
        friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
        if not _is_vdd_target_name(friendly, dev_path):
            continue
        target_key = (
            int(p.targetInfo.adapterId.HighPart),
            int(p.targetInfo.adapterId.LowPart),
            int(p.targetInfo.id),
        )
        same_adapter = (
            p.sourceInfo.adapterId.HighPart == p.targetInfo.adapterId.HighPart
            and p.sourceInfo.adapterId.LowPart == p.targetInfo.adapterId.LowPart
        )
        gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
        # Hard safety guard: never return a GDI device shared with a physical monitor.
        safe_gdi = "" if (gdi and gdi.lower() in physical_gdis) else gdi
        # Rank dedicated same-adapter non-physical GDI paths first.
        if same_adapter and safe_gdi:
            rank = 0
        elif same_adapter:
            rank = 1
        elif safe_gdi:
            rank = 2
        else:
            rank = 3
        candidates.append((rank, safe_gdi, p))
        seen_targets.add(target_key)

    candidates.sort(key=lambda item: item[0])
    results: list[tuple[str, _PATH_INFO]] = []
    dedup: set[str] = set()
    for _rank, safe_gdi, p in candidates:
        key = safe_gdi.lower() if safe_gdi else (
            f"{p.targetInfo.adapterId.HighPart}:{p.targetInfo.adapterId.LowPart}:{p.targetInfo.id}"
        )
        if key in dedup:
            continue
        dedup.add(key)
        results.append((safe_gdi, p))
    return results


def enumerate_monitors() -> list[MonitorInfo]:
    """Enumerate active Windows monitors and flag any belonging exclusively to ``MttVDD``.

    A GDI display shared with an active physical monitor (Windows ``1|2`` Duplicate
    mode) is never classified as ``is_vdd=True``.

    Returns:
        List of active ``MonitorInfo`` instances in physical desktop pixels.
    """
    if sys.platform != "win32":
        return []

    physical_gdi_names: set[str] = set()
    vdd_gdi_names: set[str] = set()
    try:
        paths, _modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
        for p in paths:
            friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
            gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
            if not gdi:
                continue
            if _is_vdd_target_name(friendly, dev_path):
                vdd_gdi_names.add(gdi.lower())
            else:
                physical_gdi_names.add(gdi.lower())
    except OSError as exc:
        logger.debug("DisplayConfig query skipped while enumerating monitors: %s", exc)

    exclusive_vdd = vdd_gdi_names - physical_gdi_names

    results: list[MonitorInfo] = []
    enum_proc_t = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _cb(hmon: int, _hdc: int, _lprc: object, _lp: int) -> bool:
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            results.append(
                MonitorInfo(
                    device_name=mi.szDevice,
                    x=int(r.left),
                    y=int(r.top),
                    width=int(r.right - r.left),
                    height=int(r.bottom - r.top),
                    is_primary=bool(mi.dwFlags & 1),
                    is_vdd=mi.szDevice.lower() in exclusive_vdd,
                )
            )
        return True

    ctypes.windll.user32.EnumDisplayMonitors(0, 0, enum_proc_t(_cb), 0)
    return results


# ---------------------------------------------------------------------------
# Driver install / deduplicate / uninstall (SetupAPI + newdev)
# ---------------------------------------------------------------------------


def is_user_admin() -> bool:
    """Return True if the current process has Windows administrator privileges."""
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _bind_setupapi_signatures() -> object:
    """Bind 64-bit-safe ctypes signatures on ``setupapi.dll``."""
    setupapi = ctypes.windll.setupapi
    setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(_GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
    ]
    setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
    setupapi.SetupDiEnumDeviceInfo.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(_SP_DEVINFO_DATA)]
    setupapi.SetupDiEnumDeviceInfo.restype = wintypes.BOOL
    setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_SP_DEVINFO_DATA),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    setupapi.SetupDiGetDeviceRegistryPropertyW.restype = wintypes.BOOL
    setupapi.SetupDiCreateDeviceInfoList.argtypes = [ctypes.POINTER(_GUID), wintypes.HWND]
    setupapi.SetupDiCreateDeviceInfoList.restype = wintypes.HANDLE
    setupapi.SetupDiCreateDeviceInfoW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        ctypes.POINTER(_GUID),
        wintypes.LPCWSTR,
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.POINTER(_SP_DEVINFO_DATA),
    ]
    setupapi.SetupDiCreateDeviceInfoW.restype = wintypes.BOOL
    setupapi.SetupDiSetDeviceRegistryPropertyW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_SP_DEVINFO_DATA),
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    setupapi.SetupDiSetDeviceRegistryPropertyW.restype = wintypes.BOOL
    setupapi.SetupDiSetClassInstallParamsW.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_SP_DEVINFO_DATA),
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    setupapi.SetupDiSetClassInstallParamsW.restype = wintypes.BOOL
    setupapi.SetupDiCallClassInstaller.argtypes = [
        wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(_SP_DEVINFO_DATA)
    ]
    setupapi.SetupDiCallClassInstaller.restype = wintypes.BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]
    setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL
    return setupapi


def _iter_vdd_devinfo(setupapi: object, hdev: int) -> list[_SP_DEVINFO_DATA]:
    """Collect all ``SP_DEVINFO_DATA`` nodes matching ``Root\\MttVDD``."""
    matches: list[_SP_DEVINFO_DATA] = []
    idx = 0
    buf = ctypes.create_unicode_buffer(512)
    needed = wintypes.DWORD(0)
    reg_type = wintypes.DWORD(0)
    while True:
        dev_info = _SP_DEVINFO_DATA()
        dev_info.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
        if not setupapi.SetupDiEnumDeviceInfo(hdev, idx, ctypes.byref(dev_info)):
            break
        idx += 1
        if setupapi.SetupDiGetDeviceRegistryPropertyW(
            hdev,
            ctypes.byref(dev_info),
            _SPDRP_HARDWAREID,
            ctypes.byref(reg_type),
            buf,
            ctypes.sizeof(buf),
            ctypes.byref(needed),
        ):
            raw = ctypes.wstring_at(buf, max(1, needed.value // 2))
            if any(entry.strip().lower() == VDD_HWID.lower() for entry in raw.split("\x00")):
                matches.append(dev_info)
    return matches


def count_vdd_devices() -> int:
    """Return the count of present ``Root\\MttVDD`` Display device nodes (no admin needed)."""
    if sys.platform != "win32":
        return 0
    setupapi = _bind_setupapi_signatures()
    guid = _display_class_guid()
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, _DIGCF_PRESENT)
    if not hdev or hdev == ctypes.c_void_p(-1).value:
        return 0
    try:
        return len(_iter_vdd_devinfo(setupapi, hdev))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)


def is_vdd_device_present() -> bool:
    """Return True if at least one ``Root\\MttVDD`` Display device node exists."""
    return count_vdd_devices() > 0


def inspect_vdd_status(install_dir: Path = VDD_INSTALL_DIR) -> VddStatus:
    """Inspect driver installation and active virtual monitor state without admin rights.

    Args:
        install_dir: Expected VDD installation directory (default ``C:\\VirtualDisplayDriver``).

    Returns:
        ``VddStatus`` snapshot.
    """
    driver_installed = (install_dir / "MttVDD.inf").is_file() and (install_dir / "MttVDD.dll").is_file()
    device_present = is_vdd_device_present()
    vdd_mon = next((m for m in enumerate_monitors() if m.is_vdd), None)
    return VddStatus(
        driver_installed=driver_installed or device_present,
        device_present=device_present,
        monitor_active=vdd_mon is not None,
        rect=(vdd_mon.x, vdd_mon.y, vdd_mon.width, vdd_mon.height) if vdd_mon is not None else None,
    )


def send_vdd_pipe_command(command: str, timeout_ms: int = 1500) -> str | None:
    """Send a UTF-16LE command to ``\\\\.\\pipe\\MTTVirtualDisplayPipe`` (no UAC needed)."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.windll.kernel32
    generic_rw = 0xC0000000
    open_existing = 3
    invalid_handle = ctypes.c_void_p(-1).value

    k32.WaitNamedPipeW(VDD_PIPE_NAME, timeout_ms)
    handle = k32.CreateFileW(VDD_PIPE_NAME, generic_rw, 0, None, open_existing, 0, None)
    if not handle or handle == invalid_handle:
        return None
    try:
        payload = command.encode("utf-16-le")
        written = wintypes.DWORD(0)
        if not k32.WriteFile(handle, payload, len(payload), ctypes.byref(written), None):
            return None
        resp_buf = ctypes.create_string_buffer(2048)
        read_n = wintypes.DWORD(0)
        if k32.ReadFile(handle, resp_buf, ctypes.sizeof(resp_buf), ctypes.byref(read_n), None):
            return resp_buf.raw[: read_n.value].decode("utf-16-le", errors="ignore").strip("\x00 \r\n")
        return ""
    finally:
        k32.CloseHandle(handle)


def _restart_vdd_device(setupapi: object) -> None:
    """Send ``DIF_PROPERTYCHANGE`` (``DICS_PROPCHANGE``) so ``MttVDD`` reloads XML immediately."""
    guid = _display_class_guid()
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, _DIGCF_PRESENT)
    if not hdev or hdev == ctypes.c_void_p(-1).value:
        return
    try:
        for dev_info in _iter_vdd_devinfo(setupapi, hdev):
            params = _SP_PROPCHANGE_PARAMS()
            params.ClassInstallHeader.cbSize = ctypes.sizeof(_SP_CLASSINSTALL_HEADER)
            params.ClassInstallHeader.InstallFunction = _DIF_PROPERTYCHANGE
            params.StateChange = _DICS_PROPCHANGE
            params.Scope = _DICS_FLAG_GLOBAL
            params.HwProfile = 0
            if setupapi.SetupDiSetClassInstallParamsW(
                hdev, ctypes.byref(dev_info), ctypes.byref(params), ctypes.sizeof(params)
            ):
                setupapi.SetupDiCallClassInstaller(_DIF_PROPERTYCHANGE, hdev, ctypes.byref(dev_info))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)


def install_vdd_direct(
    source_dir: Path | None = None,
    install_dir: Path = VDD_INSTALL_DIR,
    modes: tuple[tuple[int, int], ...] | None = None,
    strip_height: int = DEFAULT_VDD_STRIP_HEIGHT,
) -> list[str]:
    """Install/update strictly one ``Root\\MttVDD`` adapter configured with full-width strip modes.

    Removes any duplicate ``Root\\MttVDD`` device nodes left behind by earlier installs.
    Requires administrator privileges (call ``install_vdd_driver()`` to elevate via UAC).

    Args:
        source_dir: Folder containing ``MttVDD.cat/.dll/.inf`` and ``vdd_settings.xml``.
        install_dir: Target system directory (defaults to ``C:\\VirtualDisplayDriver``).
        modes: Optional explicit ``(width, height)`` resolution list.
        strip_height: Desired height when deriving modes from the primary monitor width.

    Returns:
        Human-readable list of performed installation steps.
    """
    if sys.platform != "win32":
        raise OSError("Virtual Display Driver installation is only supported on Windows.")
    import winreg

    src = Path(source_dir) if source_dir is not None else VDD_DRIVER_DIR
    for fname in (*VDD_FILES, "vdd_settings.xml"):
        if not (src / fname).is_file():
            raise FileNotFoundError(f"Missing VDD driver file: {src / fname}")

    monitors_now = enumerate_monitors()
    target_modes = modes if modes is not None else get_vdd_candidate_modes(monitors_now, strip_height)
    target_hz = get_primary_refresh_rate(monitors_now)
    actions: list[str] = []

    install_dir.mkdir(parents=True, exist_ok=True)
    for fname in VDD_FILES:
        shutil.copy2(src / fname, install_dir / fname)
    template_xml = (src / "vdd_settings.xml").read_text(encoding="utf-8", errors="replace")
    configured_xml = build_vdd_settings_xml(
        template_xml, modes=target_modes, count=1, target_hz=target_hz
    )
    (install_dir / "vdd_settings.xml").write_text(configured_xml, encoding="utf-8")
    actions.append(f"Wrote VDD files & XML ({target_modes} @ {target_hz}Hz) -> {install_dir}")

    with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, VDD_REG_KEY) as key:
        winreg.SetValueEx(key, "VDDPATH", 0, winreg.REG_SZ, str(install_dir))
    actions.append(f"Registered HKLM\\{VDD_REG_KEY}\\VDDPATH = {install_dir}")

    setupapi = _bind_setupapi_signatures()
    newdev = ctypes.windll.newdev
    guid = _display_class_guid()

    # Deduplicate existing Root\MttVDD nodes so strictly one adapter remains.
    hdev_existing = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, _DIGCF_PRESENT)
    existing_count = 0
    if hdev_existing and hdev_existing != ctypes.c_void_p(-1).value:
        try:
            existing_nodes = _iter_vdd_devinfo(setupapi, hdev_existing)
            existing_count = len(existing_nodes)
            if existing_count > 1:
                for extra_node in existing_nodes[1:]:
                    if setupapi.SetupDiCallClassInstaller(_DIF_REMOVE, hdev_existing, ctypes.byref(extra_node)):
                        actions.append("Removed duplicate Virtual Display Driver device node.")
                existing_count = 1
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(hdev_existing)

    if existing_count == 0:
        hdev = setupapi.SetupDiCreateDeviceInfoList(ctypes.byref(guid), None)
        if not hdev or hdev == ctypes.c_void_p(-1).value:
            raise OSError(f"SetupDiCreateDeviceInfoList failed (err={ctypes.GetLastError()})")
        try:
            dev_info = _SP_DEVINFO_DATA()
            dev_info.cbSize = ctypes.sizeof(_SP_DEVINFO_DATA)
            if not setupapi.SetupDiCreateDeviceInfoW(
                hdev,
                "Display",
                ctypes.byref(guid),
                "Virtual Display Driver",
                None,
                _DICD_GENERATE_ID,
                ctypes.byref(dev_info),
            ):
                raise OSError(f"SetupDiCreateDeviceInfoW failed (err={ctypes.GetLastError()})")

            hwid_buf = ctypes.create_unicode_buffer(VDD_HWID + "\x00\x00")
            if not setupapi.SetupDiSetDeviceRegistryPropertyW(
                hdev,
                ctypes.byref(dev_info),
                _SPDRP_HARDWAREID,
                hwid_buf,
                ctypes.sizeof(hwid_buf),
            ):
                raise OSError(f"SetupDiSetDeviceRegistryPropertyW failed (err={ctypes.GetLastError()})")

            if not setupapi.SetupDiCallClassInstaller(_DIF_REGISTERDEVICE, hdev, ctypes.byref(dev_info)):
                raise OSError(f"SetupDiCallClassInstaller(DIF_REGISTERDEVICE) failed (err={ctypes.GetLastError()})")
            actions.append(f"Created device node {VDD_HWID}")
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(hdev)

    inf_path = install_dir / "MttVDD.inf"
    newdev.UpdateDriverForPlugAndPlayDevicesW.argtypes = [
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.BOOL),
    ]
    newdev.UpdateDriverForPlugAndPlayDevicesW.restype = wintypes.BOOL
    reboot = wintypes.BOOL(False)
    if not newdev.UpdateDriverForPlugAndPlayDevicesW(
        None, VDD_HWID, str(inf_path), _INSTALLFLAG_FORCE, ctypes.byref(reboot)
    ):
        raise OSError(f"UpdateDriverForPlugAndPlayDevicesW failed (err={ctypes.GetLastError()})")
    actions.append(f"Bound driver package {inf_path}")

    # Reload driver so the updated full-width XML resolutions take effect immediately.
    if send_vdd_pipe_command("RELOAD_DRIVER", timeout_ms=800) is None:
        _restart_vdd_device(setupapi)
    time.sleep(0.8)
    return actions


def uninstall_vdd_direct(install_dir: Path = VDD_INSTALL_DIR) -> list[str]:
    """Remove all ``Root\\MttVDD`` device nodes, registry key, and install folder."""
    if sys.platform != "win32":
        return []
    import winreg

    actions: list[str] = []
    setupapi = _bind_setupapi_signatures()
    guid = _display_class_guid()
    # Flags=0 includes disabled or non-present Root\MttVDD nodes so nothing lingers.
    hdev = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0)
    if hdev and hdev != ctypes.c_void_p(-1).value:
        try:
            for dev_info in _iter_vdd_devinfo(setupapi, hdev):
                if setupapi.SetupDiCallClassInstaller(_DIF_REMOVE, hdev, ctypes.byref(dev_info)):
                    actions.append(f"Removed device node {VDD_HWID}")
        finally:
            setupapi.SetupDiDestroyDeviceInfoList(hdev)

    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, VDD_REG_KEY)
        actions.append(f"Removed registry key HKLM\\{VDD_REG_KEY}")
    except FileNotFoundError:
        pass
    except OSError as exc:
        logger.warning("Could not delete registry key %s: %s", VDD_REG_KEY, exc)

    if install_dir.exists():
        shutil.rmtree(install_dir, ignore_errors=True)
        actions.append(f"Removed {install_dir}")
    return actions


def _wait_for_vdd_output_ready(
    expected_modes: tuple[tuple[int, int], ...] | None = None,
    timeout_sec: float = 10.0,
) -> list[tuple[str, _PATH_INFO]]:
    """Poll until ``MttVDD`` exposes an available DisplayConfig output path and mode.

    After ``UpdateDriverForPlugAndPlayDevicesW`` registers the adapter, Windows
    UMDF/IddCx takes a moment to publish the virtual output path and advertised
    ``DEVMODEW`` resolutions. Polling prevents install-to-enable races.

    Args:
        expected_modes: Optional ``(width, height)`` modes; waits until at least
            one matches via ``EnumDisplaySettingsW`` before returning.
        timeout_sec: Maximum wait duration in seconds.

    Returns:
        List of available ``(gdi_name, path_info)`` entries (may be empty on timeout).
    """
    deadline = time.monotonic() + timeout_sec
    last_devices: list[tuple[str, _PATH_INFO]] = []
    while True:
        devices = _find_vdd_gdi_devices()
        if devices:
            last_devices = devices
            if not expected_modes:
                return devices
            target_gdi = devices[0][0]
            if target_gdi and any(
                _find_matching_devmode(target_gdi, w, h) is not None for w, h in expected_modes
            ):
                return devices
        if time.monotonic() >= deadline:
            return last_devices
        time.sleep(0.25)


def run_elevated_helper(flag: str, extra_args: str) -> None:
    """Run a built-in launcher operation via UAC and check its exit code.

    Args:
        flag: Internal helper option.
        extra_args: Windows-quoted arguments for the selected operation.

    Raises:
        OSError: Elevation was declined, failed or timed out.
        RuntimeError: The child failed to complete its operation.
    """
    if sys.platform != "win32":
        raise OSError("Elevation requires Windows.")

    tail = f" {extra_args}" if extra_args else ""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = f"{flag}{tail}"
    else:
        entry = Path(__file__).resolve().parent.parent / "run_server.py"
        exe = sys.executable
        params = f'"{entry}" {flag}{tail}'

    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
    sei.fMask = _SEE_MASK_NOCLOSEPROCESS
    sei.hwnd = None
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = params
    sei.lpDirectory = None
    sei.nShow = 0  # SW_HIDE

    shell32 = ctypes.windll.shell32
    k32 = ctypes.windll.kernel32
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise PermissionError(
            "Administrator permission was declined or failed."
        )

    if not sei.hProcess:
        raise RuntimeError("Elevation returned no process handle.")
    try:
        wait_rc = k32.WaitForSingleObject(sei.hProcess, 30_000)
        if wait_rc != _WAIT_OBJECT_0:
            raise TimeoutError(f"Timed out waiting for elevated helper ({flag}).")
        exit_code = wintypes.DWORD(1)
        if not k32.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code)) or exit_code.value != 0:
            raise RuntimeError(
                f"Elevated helper ({flag}) failed with exit code {exit_code.value}."
            )
    finally:
        k32.CloseHandle(sei.hProcess)


def _run_elevated_vdd_op(
    flag: str,
    extra_args: str,
    wait_fn: object,
) -> None:
    """Invoke our own exe/script via UAC, wait for process exit, then verify state."""
    run_elevated_helper(flag, extra_args)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if wait_fn():
            return
        time.sleep(0.25)
    raise TimeoutError(f"Timed out verifying Virtual Display Driver update ({flag}).")


def install_vdd_driver(
    source_dir: Path | None = None,
    install_dir: Path = VDD_INSTALL_DIR,
    strip_height: int = DEFAULT_VDD_STRIP_HEIGHT,
) -> list[str]:
    """Ensure exactly one ``MttVDD`` adapter is installed with full-width strip modes.

    Automatically cleans up duplicate device nodes or outdated ``vdd_settings.xml``
    resolutions via one UAC prompt when needed, then waits until Windows finishes
    publishing the virtual output path.

    Args:
        source_dir: Optional override directory containing the 4 VDD driver files.
        install_dir: Target install folder (default ``C:\\VirtualDisplayDriver``).
        strip_height: Desired height of the wide export strip below primary.

    Returns:
        Human-readable list of performed actions.
    """
    src = Path(source_dir) if source_dir is not None else VDD_DRIVER_DIR
    monitors_now = enumerate_monitors()
    target_modes = get_vdd_candidate_modes(monitors_now, strip_height)
    target_hz = get_primary_refresh_rate(monitors_now)
    xml_path = install_dir / "vdd_settings.xml"

    if (
        count_vdd_devices() == 1
        and (install_dir / "MttVDD.inf").is_file()
        and _xml_has_modes(xml_path, target_modes, target_hz=target_hz)
    ):
        _wait_for_vdd_output_ready(target_modes, timeout_sec=5.0)
        return ["Virtual Display Driver is already installed and configured."]

    if is_user_admin():
        actions = install_vdd_direct(source_dir=src, install_dir=install_dir, modes=target_modes)
        _wait_for_vdd_output_ready(target_modes, timeout_sec=10.0)
        return actions

    _run_elevated_vdd_op(
        "--elevated-vdd-install",
        f'"{src}" --vdd-height {int(strip_height)}',
        lambda: count_vdd_devices() == 1 and _xml_has_modes(xml_path, target_modes, target_hz=target_hz),
    )
    _wait_for_vdd_output_ready(target_modes, timeout_sec=10.0)
    return [f"Installed/updated single Virtual Display Driver ({target_modes} @ {target_hz}Hz) -> {install_dir}"]


def uninstall_vdd_driver(install_dir: Path = VDD_INSTALL_DIR) -> list[str]:
    """Remove all ``MttVDD`` devices and files, elevating via UAC only if needed."""
    if not is_vdd_device_present() and not install_dir.exists():
        return []
    if is_user_admin():
        return uninstall_vdd_direct(install_dir=install_dir)
    _run_elevated_vdd_op("--elevated-vdd-uninstall", "", lambda: count_vdd_devices() == 0)
    return ["Removed Virtual Display Driver."]


# ---------------------------------------------------------------------------
# Zero-UAC runtime spin-up, full-width sizing & below-primary positioning
# ---------------------------------------------------------------------------


def _find_matching_devmode(
    gdi_name: str,
    target_w: int,
    target_h: int,
    target_hz: int = 60,
) -> _DEVMODEW | None:
    """Find the best advertised ``DEVMODEW`` matching ``(target_w, target_h, target_hz)``."""
    user32 = ctypes.windll.user32
    best: _DEVMODEW | None = None
    best_hz_diff = 10_000
    idx = 0
    while True:
        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        if not user32.EnumDisplaySettingsW(gdi_name, idx, ctypes.byref(dm)):
            break
        idx += 1
        if dm.dmPelsWidth == target_w and dm.dmPelsHeight == target_h:
            diff = abs(int(dm.dmDisplayFrequency) - int(target_hz))
            if diff < best_hz_diff:
                best = dm
                best_hz_diff = diff
                if diff == 0:
                    break
    return best


def _attach_via_change_display_settings(
    gdi_name: str,
    placement: VddPlacement,
    target_hz: int = 60,
) -> bool:
    """Attach, resize, match refresh rate, and position ``gdi_name`` via ``ChangeDisplaySettingsExW``."""
    user32 = ctypes.windll.user32
    dm = _find_matching_devmode(gdi_name, placement.width, placement.height, target_hz=target_hz)
    if dm is None:
        return False
    dm.dmPositionX = placement.x
    dm.dmPositionY = placement.y
    dm.dmFields = _DM_POSITION | _DM_PELSWIDTH | _DM_PELSHEIGHT | _DM_DISPLAYFREQUENCY
    rc1 = user32.ChangeDisplaySettingsExW(
        gdi_name, ctypes.byref(dm), None, _CDS_UPDATEREGISTRY | _CDS_NORESET, None
    )
    if rc1 != 0:
        logger.debug("ChangeDisplaySettingsExW(%s) returned %d", gdi_name, rc1)
        return False
    rc2 = user32.ChangeDisplaySettingsExW(None, None, None, 0, None)
    if rc2 != 0:
        logger.debug("ChangeDisplaySettingsExW(apply) returned %d", rc2)
        return False
    return True


def _attach_via_display_config(
    vdd_path: _PATH_INFO,
    placement: VddPlacement,
) -> bool:
    """Fallback attach using ``SetDisplayConfig`` letting Windows choose target timings."""
    active_paths, active_modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
    new_paths = [
        p
        for p in active_paths
        if not (
            p.targetInfo.adapterId.LowPart == vdd_path.targetInfo.adapterId.LowPart
            and p.targetInfo.adapterId.HighPart == vdd_path.targetInfo.adapterId.HighPart
            and p.targetInfo.id == vdd_path.targetInfo.id
        )
    ]
    new_modes = list(active_modes)

    src_mode = _MODE_INFO()
    src_mode.infoType = _DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE
    src_mode.id = vdd_path.sourceInfo.id
    src_mode.adapterId = vdd_path.sourceInfo.adapterId
    src_mode.u.sourceMode.width = placement.width
    src_mode.u.sourceMode.height = placement.height
    src_mode.u.sourceMode.pixelFormat = _DISPLAYCONFIG_PIXELFORMAT_32BPP
    src_mode.u.sourceMode.position.x = placement.x
    src_mode.u.sourceMode.position.y = placement.y
    src_idx = len(new_modes)
    new_modes.append(src_mode)

    attached = _PATH_INFO()
    attached.sourceInfo.adapterId = vdd_path.sourceInfo.adapterId
    attached.sourceInfo.id = vdd_path.sourceInfo.id
    attached.sourceInfo.modeInfoIdx = src_idx
    attached.targetInfo.adapterId = vdd_path.targetInfo.adapterId
    attached.targetInfo.id = vdd_path.targetInfo.id
    # Let Windows select the driver's real target timing instead of fabricating pixelRate.
    attached.targetInfo.modeInfoIdx = _DISPLAYCONFIG_PATH_MODE_IDX_INVALID
    attached.flags = _DISPLAYCONFIG_PATH_ACTIVE
    new_paths.append(attached)

    p_arr = (_PATH_INFO * len(new_paths))(*new_paths)
    m_arr = (_MODE_INFO * len(new_modes))(*new_modes)
    flags = _SDC_APPLY | _SDC_USE_SUPPLIED_DISPLAY_CONFIG | _SDC_ALLOW_CHANGES | _SDC_SAVE_TO_DATABASE
    rc = ctypes.windll.user32.SetDisplayConfig(len(new_paths), p_arr, len(new_modes), m_arr, flags)
    if rc != 0:
        logger.debug("SetDisplayConfig fallback returned %d", rc)
        return False
    return True


def _detach_single_gdi_device(gdi_name: str) -> None:
    """Detach one display device from the Windows desktop via ``ChangeDisplaySettingsExW``."""
    user32 = ctypes.windll.user32
    dm = _DEVMODEW()
    dm.dmSize = ctypes.sizeof(_DEVMODEW)
    dm.dmFields = _DM_POSITION | _DM_PELSWIDTH | _DM_PELSHEIGHT
    dm.dmPelsWidth = 0
    dm.dmPelsHeight = 0
    user32.ChangeDisplaySettingsExW(
        gdi_name, ctypes.byref(dm), None, _CDS_UPDATEREGISTRY | _CDS_NORESET, None
    )
    user32.ChangeDisplaySettingsExW(None, None, None, 0, None)


def enable_vdd_monitor(
    candidate_modes: tuple[tuple[int, int], ...] | None = None,
    strip_height: int = DEFAULT_VDD_STRIP_HEIGHT,
) -> VddPlacement:
    """Attach and position **one** full-width virtual monitor directly below primary.

    Detaches any extra active VDD monitors first, tries each candidate resolution
    (``primary_w × strip_height`` then ``primary_w × 480``), and verifies the final
    monitor position matches ``placement``.

    Args:
        candidate_modes: Optional explicit ``(width, height)`` modes to try.
        strip_height: Desired strip height when deriving modes from primary width.

    Returns:
        Verified ``VddPlacement`` reported by Windows once active.

    Raises:
        RuntimeError: If the driver is missing or Windows rejects all candidate modes.
    """
    if sys.platform != "win32":
        raise RuntimeError("Virtual Display Driver is only supported on Windows.")
    if not is_vdd_device_present():
        raise RuntimeError("Virtual Display Driver device (Root\\MttVDD) is not installed.")

    # Exit Windows Duplicate (1|2) mode before reading monitor geometry or attaching.
    _unclone_vdd_if_duplicated()

    monitors_now = enumerate_monitors()
    modes = (
        candidate_modes
        if candidate_modes is not None
        else get_vdd_candidate_modes(monitors_now, strip_height)
    )
    vdd_devices = _wait_for_vdd_output_ready(modes, timeout_sec=10.0)
    if not vdd_devices:
        raise RuntimeError("No available Virtual Display Driver output path found.")

    physical_gdis = _get_active_physical_gdi_names()
    # Ensure no stray secondary virtual monitors stay attached (never touch physical monitors).
    for extra_gdi, _extra_path in vdd_devices[1:]:
        if extra_gdi and extra_gdi.lower() not in physical_gdis:
            _detach_single_gdi_device(extra_gdi)

    target_gdi, target_path = vdd_devices[0]
    if target_gdi and target_gdi.lower() in physical_gdis:
        target_gdi = ""
    monitors = enumerate_monitors()
    target_hz = get_primary_refresh_rate(monitors)

    last_err = "no matching modes advertised by MttVDD"
    for w, h in modes:
        placement = compute_vdd_placement(monitors, w, h)
        ok = False
        if target_gdi:
            ok = _attach_via_change_display_settings(target_gdi, placement, target_hz=target_hz)
        if not ok:
            ok = _attach_via_display_config(target_path, placement)
            if ok:
                time.sleep(0.35)
                physical_gdis = _get_active_physical_gdi_names()
                if not target_gdi or target_gdi.lower() in physical_gdis:
                    refreshed = _find_vdd_gdi_devices()
                    target_gdi = next(
                        (g for g, _ in refreshed if g and g.lower() not in physical_gdis), ""
                    )
                if target_gdi:
                    # Re-apply exact resolution, matched refresh rate, and position after attach.
                    _attach_via_change_display_settings(target_gdi, placement, target_hz=target_hz)

        if not ok:
            last_err = f"Windows rejected mode {w}x{h} on {target_gdi or 'VDD'}"
            continue

        time.sleep(0.45)
        actual_vdd = next((m for m in enumerate_monitors() if m.is_vdd), None)
        if actual_vdd is None:
            last_err = f"Virtual monitor did not become active for {w}x{h}"
            continue

        # If Windows placed it at a default edge, do one explicit move pass.
        if (actual_vdd.x != placement.x or actual_vdd.y != placement.y) and target_gdi:
            _attach_via_change_display_settings(target_gdi, placement, target_hz=target_hz)
            time.sleep(0.35)
            actual_vdd = next((m for m in enumerate_monitors() if m.is_vdd), actual_vdd)

        edge = "below" if actual_vdd.y >= placement.primary_height else "right"
        return VddPlacement(
            actual_vdd.x,
            actual_vdd.y,
            actual_vdd.width,
            actual_vdd.height,
            placement.primary_width,
            placement.primary_height,
            edge,
        )

    raise RuntimeError(f"Could not enable Virtual Display ({modes}): {last_err}")


def disable_vdd_monitor() -> bool:
    """Detach all active ``MttVDD`` virtual monitors with zero UAC prompt.

    Returns:
        True if at least one virtual monitor was detached, False if none was active.
    """
    if sys.platform != "win32":
        return False
    try:
        active_paths, active_modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
    except OSError:
        return False

    # Collect physical GDI names first so Duplicate (1|2) mode can never detach a real monitor.
    physical_gdis: set[str] = set()
    for p in active_paths:
        friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
        if not _is_vdd_target_name(friendly, dev_path):
            gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
            if gdi:
                physical_gdis.add(gdi.lower())

    kept_paths: list[_PATH_INFO] = []
    removed = False
    for p in active_paths:
        friendly, dev_path = _get_target_names(p.targetInfo.adapterId, p.targetInfo.id)
        if _is_vdd_target_name(friendly, dev_path):
            removed = True
            gdi = _get_source_gdi_name(p.sourceInfo.adapterId, p.sourceInfo.id)
            if gdi and gdi.lower() not in physical_gdis:
                _detach_single_gdi_device(gdi)
            continue
        kept_paths.append(p)

    if not removed:
        return False

    # Confirm removal via SetDisplayConfig if any VDD path remained active.
    try:
        remaining, remaining_modes = _query_display_config(_QDC_ONLY_ACTIVE_PATHS)
        still_vdd = [
            p
            for p in remaining
            if _is_vdd_target_name(*_get_target_names(p.targetInfo.adapterId, p.targetInfo.id))
        ]
        if still_vdd and kept_paths:
            clean_paths = [p for p in remaining if p not in still_vdd]
            if clean_paths:
                p_arr = (_PATH_INFO * len(clean_paths))(*clean_paths)
                m_arr = (_MODE_INFO * len(remaining_modes))(*remaining_modes)
                flags = _SDC_APPLY | _SDC_USE_SUPPLIED_DISPLAY_CONFIG | _SDC_ALLOW_CHANGES | _SDC_SAVE_TO_DATABASE
                ctypes.windll.user32.SetDisplayConfig(
                    len(clean_paths), p_arr, len(remaining_modes), m_arr, flags
                )
    except OSError:
        pass
    return True


_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _ProcessEntry32W(ctypes.Structure):
    """Win32 ``PROCESSENTRY32W`` struct used to enumerate running executables."""

    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def is_dcs_running() -> bool:
    """Return whether DCS.exe is running, including a minimized game."""
    return find_dcs_pid() is not None


def find_dcs_pid() -> int | None:
    """Return a DCS.exe process ID from the Windows snapshot, or None."""
    if sys.platform != "win32":
        return None

    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE_VALUE:
        return None
    try:
        entry = _ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == "dcs.exe":
                return int(entry.th32ProcessID)
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return False
