"""C-130J-30 device IDs, command tables, and AP/REF/AFCS telemetry normalizer.

Command IDs match ``Cockpit/Scripts/command_defs.lua`` where ``P_CNI`` and
``C_CNI`` each reset the counter to 3000 before declaring identical button
sequences starting at 3001.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# DCS device IDs from C-130J Cockpit/Scripts/devices.lua.
SEAT_DEVICE_IDS: dict[str, int] = {
    "pilot": 25,    # P_CNI
    "copilot": 26,  # C_CNI
}

VALID_SEATS = tuple(SEAT_DEVICE_IDS.keys())


@dataclass(frozen=True)
class CniCommand:
    """Represents a clickable CNI-MU button command and its press/release values."""

    cmd_id: int
    press_value: float = 1.0
    release_value: float = 0.0


# Exact command table derived from C-130J command_defs.lua (P_CNI / C_CNI).
CNI_COMMANDS: dict[str, CniCommand] = {
    # Line select keys (left top-to-bottom, then right top-to-bottom).
    "LSK_L1": CniCommand(3001),
    "LSK_L2": CniCommand(3002),
    "LSK_L3": CniCommand(3003),
    "LSK_L4": CniCommand(3004),
    "LSK_L5": CniCommand(3005),
    "LSK_L6": CniCommand(3006),
    "LSK_R1": CniCommand(3007),
    "LSK_R2": CniCommand(3008),
    "LSK_R3": CniCommand(3009),
    "LSK_R4": CniCommand(3010),
    "LSK_R5": CniCommand(3011),
    "LSK_R6": CniCommand(3012),
    # Mode / page keys.
    "COMM_TUNE": CniCommand(3013),
    "TOLD": CniCommand(3014),
    "NAV_CTRL": CniCommand(3015),
    "INDEX": CniCommand(3016),
    "MC_INDX": CniCommand(3017),
    "DIR": CniCommand(3018),
    "LEGS": CniCommand(3019),
    "MARK": CniCommand(3020),
    "IFF": CniCommand(3021),
    "NAV_TUNE": CniCommand(3022),
    "MSN": CniCommand(3023),
    "CAPS": CniCommand(3024),
    # Action / paging / edit keys.
    "EXEC": CniCommand(3025),
    "NEXT": CniCommand(3026),
    "PREV": CniCommand(3027),
    "DEL": CniCommand(3028),
    "CLR": CniCommand(3029),
    # Numeric keypad.
    "KBD_0": CniCommand(3030),
    "KBD_1": CniCommand(3031),
    "KBD_2": CniCommand(3032),
    "KBD_3": CniCommand(3033),
    "KBD_4": CniCommand(3034),
    "KBD_5": CniCommand(3035),
    "KBD_6": CniCommand(3036),
    "KBD_7": CniCommand(3037),
    "KBD_8": CniCommand(3038),
    "KBD_9": CniCommand(3039),
    "KBD_DOT": CniCommand(3040),
    "KBD_PLUSMINUS": CniCommand(3041),
    # Alpha keypad (A..Z = 3042..3067).
    **{f"KBD_{chr(ord('A') + i)}": CniCommand(3042 + i) for i in range(26)},
    "KBD_SLASH": CniCommand(3068),
    "KBD_SPACE": CniCommand(3069),
    # Brightness rocker uses stop_value = 0.5 in clickable_defs.lua (cni_brt).
    "BRT_UP": CniCommand(3070, press_value=1.0, release_value=0.5),
    "BRT_DN": CniCommand(3071, press_value=0.0, release_value=0.5),
}

# Autopilot / REF-MODE / AFCS / Heading-Course device IDs from C-130J devices.lua.
DEV_PILOT_CPT = 33       # PILOT_CPT_INTERFACE
DEV_COPILOT_CPT = 34     # COPILOT_CPT_INTERFACE
DEV_PILOT_REF = 37       # PILOT_REF_MODE_PANEL
DEV_COPILOT_REF = 38     # COPILOT_REF_MODE_PANEL
DEV_AP_INTERFACE = 52    # AP_INTERFACE

# 6-position REF SELECT rotary values from Input/C-130J/joystick/default.lua.
REF_SELECT_VALUES: dict[str, float] = {
    "HP": -0.8,
    "RAD_ALT": -0.4,
    "IAS": 0.0,
    "FPA": 0.4,
    "MINS": 0.8,
}

AP_MODE_LIGHT_KEYS: tuple[str, ...] = (
    "warn", "caut", "alt", "vs", "sel", "ias", "hdg", "nav", "caps", "appr", "at",
)
AP_ANNUN_KEYS: tuple[str, ...] = (
    "ap_on", "ap_dsng", "ptch_off", "lat_off", "nav_arm", "nav_capt",
    "gs_arm", "gs_capt", "go_arnd", "back_loc", "cat2_arm", "cat2",
)


def decode_ref_select_mode(val: float | int | None) -> str:
    """Snap a raw REF SELECT draw argument (arg 110/111) to its mode label.

    Args:
        val: Numeric draw argument read from DCS.

    Returns:
        One of ``"HP"``, ``"RAD_ALT"``, ``"IAS"``, ``"FPA"``, ``"MINS"``, or ``"NONE"``.
    """
    if val is None:
        return "NONE"
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return "NONE"
    best_mode = "NONE"
    best_dist = 0.2
    for mode, target in REF_SELECT_VALUES.items():
        dist = abs(fval - target)
        if dist <= best_dist:
            best_dist = dist
            best_mode = mode
    return best_mode


@dataclass(frozen=True)
class ApCommandSpec:
    """Maps one Autopilot/REF/AFCS push button across Pilot and Copilot seats."""

    pilot_dev: int
    copilot_dev: int
    pilot_cmd: int
    copilot_cmd: int
    press_value: float = 1.0
    release_value: float = 0.0


# Momentary button mappings verified from C-130J command_defs.lua and clickabledata.lua.
AP_BUTTON_COMMANDS: dict[str, ApCommandSpec] = {
    # Glareshield AP MODE buttons (AP_INTERFACE device 52).
    "alt": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3001, 3021),
    "sel": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3002, 3022),
    "hdg": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3003, 3023),
    "nav": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3004, 3024),
    "appr": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3005, 3025),
    "vs": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3006, 3026),
    "ias": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3007, 3027),
    "caps": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3008, 3028),
    "at": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3009, 3029),
    # Unused/blank mode switch in row 2 (clickable in cockpit; has no lamp arg).
    "blank": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3010, 3030),
    # Master Warning / Caution pushlights (on-side REF_MODE_PANEL device 37/38).
    "warn": ApCommandSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3009, 3009, press_value=1.0, release_value=-1.0),
    "caut": ApCommandSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3010, 3010, press_value=1.0, release_value=-1.0),
    # Encoder push / center / sync actions.
    "ref_push": ApCommandSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3003, 3003),
    "alt_sync": ApCommandSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3006, 3006),
    "baro_std": ApCommandSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3008, 3008),
    "hdg_sync": ApCommandSpec(DEV_PILOT_CPT, DEV_COPILOT_CPT, 3003, 3003),
    "crs_sync": ApCommandSpec(DEV_PILOT_CPT, DEV_COPILOT_CPT, 3004, 3004),
    "afcs_turn_ctr": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3037, 3037),
    # AFCS axis disengage switches (shared pedestal panel).
    "afcs_pitch_off": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3013, 3013),
    "afcs_lat_off": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3014, 3014),
    # Yoke Autopilot Disconnect (PILOT_AP.ap_off on shared AP_INTERFACE device 52).
    "ap_disc": ApCommandSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3017, 3017),
}


@dataclass(frozen=True)
class ApWheelSpec:
    """Describes one rotary encoder / thumbwheel's DCS device, command, and input model."""

    pilot_dev: int
    copilot_dev: int
    cmd_id: int
    mode: str  # "discrete_burst" | "relative_float" | "bounded_abs"
    step: float = 0.15
    max_abs: float = 3.0
    min_val: float = -1.0
    max_val: float = 1.0


# Input models verified empirically in live DCS C-130J-30 testing:
# - REF/MODE encoders ignore magnitude and move 1 click per call (burst-friendly).
# - HDG/CRS step cleanly at ±0.10 per 1 deg; sub-0.10 floats rotate the 3D knob
#   without stepping integer degrees, so emit discrete ±0.10 tick bursts.
# - AFCS TURN is bounded absolute [-1..+1] (arg 70); AFCS PITCH is relative float (arg 71).
AP_WHEEL_SPECS: dict[str, ApWheelSpec] = {
    "alt_sel": ApWheelSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3005, "discrete_burst", step=0.15),
    "baro": ApWheelSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3007, "discrete_burst", step=0.15),
    "ref_set": ApWheelSpec(DEV_PILOT_REF, DEV_COPILOT_REF, 3002, "discrete_burst", step=0.15),
    "hdg": ApWheelSpec(DEV_PILOT_CPT, DEV_COPILOT_CPT, 3001, "discrete_burst", step=0.10),
    "crs": ApWheelSpec(DEV_PILOT_CPT, DEV_COPILOT_CPT, 3002, "discrete_burst", step=0.10),
    "afcs_turn": ApWheelSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3016, "bounded_abs", min_val=-1.0, max_val=1.0),
    "afcs_pitch": ApWheelSpec(DEV_AP_INTERFACE, DEV_AP_INTERFACE, 3015, "relative_float", max_abs=1.0),
}


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Convert an arbitrary JSON field to a finite float, falling back on error."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if out == out else default


def _safe_optional_float(value: Any) -> float | None:
    """Convert an arbitrary JSON field to a finite float, or ``None`` if unavailable."""
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out or out == float("inf") or out == float("-inf"):
        return None
    return out


def _safe_str(value: Any) -> str | None:
    """Convert a JSON readout value to a stripped string, or ``None`` when blank."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def normalize_ap_state(raw_ap: Any) -> dict[str, Any]:
    """Normalize incoming DCS AP/REF/AFCS telemetry into a predictable UI schema.

    Args:
        raw_ap: Optional ``ap`` dict emitted by ``c130j.lua``.

    Returns:
        Dictionary guaranteed to contain all AP/REF/AFCS keys expected by the frontend.
    """
    src = raw_ap if isinstance(raw_ap, dict) else {}
    mode_raw = src.get("mode_lights") if isinstance(src.get("mode_lights"), dict) else {}
    annun_raw = src.get("annun") if isinstance(src.get("annun"), dict) else {}
    afcs_raw = src.get("afcs") if isinstance(src.get("afcs"), dict) else {}

    ref_select = _safe_float(src.get("ref_select"), 0.0)
    raw_hdg_cur = _safe_optional_float(src.get("hdg_cur"))
    hdg_cur: float | None = None
    if raw_hdg_cur is not None:
        hdg_cur = round(raw_hdg_cur % 360.0, 2)
        if hdg_cur >= 360.0:
            hdg_cur = 0.0
    return {
        "ref_select": round(ref_select, 3),
        "ref_mode": decode_ref_select_mode(src.get("ref_select")),
        "ref_value": _safe_str(src.get("ref_value")),
        "alt_sel": _safe_str(src.get("alt_sel")),
        "baro": _safe_str(src.get("baro")),
        "baro_unit": _safe_str(src.get("baro_unit")),
        "hdg_cur": hdg_cur,
        "hdg_sel": _safe_str(src.get("hdg_sel")),
        "crs_sel": _safe_str(src.get("crs_sel")),
        "cdi_src": _safe_str(src.get("cdi_src")),
        "ias_ref": _safe_str(src.get("ias_ref")),
        "mins": _safe_str(src.get("mins")),
        "rad_alt_min": _safe_str(src.get("rad_alt_min")),
        "mode_lights": {k: round(_safe_float(mode_raw.get(k), 0.0), 3) for k in AP_MODE_LIGHT_KEYS},
        "annun": {k: round(_safe_float(annun_raw.get(k), 0.0), 3) for k in AP_ANNUN_KEYS},
        "afcs": {
            "eng_p": _safe_float(afcs_raw.get("eng_p"), 0.0) > 0.5,
            "eng_cp": _safe_float(afcs_raw.get("eng_cp"), 0.0) > 0.5,
            "turn": round(_safe_float(afcs_raw.get("turn"), 0.0), 4),
            "pitch": round(_safe_float(afcs_raw.get("pitch"), 0.0), 4),
            "pitch_off": round(_safe_float(afcs_raw.get("pitch_off"), 0.0), 3),
            "lat_off": round(_safe_float(afcs_raw.get("lat_off"), 0.0), 3),
        },
    }
