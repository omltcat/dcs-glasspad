"""DCS GlassPad aircraft plugin for the F-16C Viper (ICP + DED).

The module reads the Data Entry Display (DED, ``list_indication(6)``) and the
Integrated Control Panel (ICP) switch/knob draw arguments straight from DCS's
standard export API, so it only ever needs the base export script (mode
``"none"``): no Display Export viewports and no game patch.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Callable

from aircraft.f16c.dedfont import ensure_ded_font
from backend.aircraft_base import (
    AircraftBackend,
    AircraftMetadata,
    AircraftModule,
    SendDcsCommandFn,
)
from backend.config import RuntimeSettings, load_ui_preferences

logger = logging.getLogger(__name__)

AIRCRAFT_ID = "f16c"
_AIRCRAFT_ROOT = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# DCS F-16C interface definitions
# ---------------------------------------------------------------------------
# Command IDs and argument semantics are derived from
# Mods/aircraft/F-16C/Cockpit/Scripts/command_defs.lua, clickabledata.lua, and
# clickable_defs.lua. Values sent to performClickableAction():
#   * push buttons: 1.0 while pressed, 0.0 on release (button_prototype)
#   * rocker switches: +1.0 / -1.0 while held, 0.0 on release (spring loaded)
#   * FLIR GAIN/LVL/AUTO: absolute -1 / 0 / 1 (default_3_position_tumb)
#   * knobs: absolute 0.0..1.0 potentiometer position
UFC_DEVICE_ID = 17
# The F-16C is single-seat; the frontend and Lua module use the generic "pilot" channel key.
CHANNEL = "pilot"
DED_INDICATOR_ID = 6
DED_ROWS = 5
DED_COLS = 24

ICP_BUTTONS: dict[str, int] = {
    # Override buttons (top row).
    "COM1": 3012,
    "COM2": 3013,
    "IFF": 3014,
    "LIST": 3015,
    # Master mode buttons.
    "AA": 3018,
    "AG": 3019,
    # Priority function / data entry keypad.
    "D0": 3002,
    "D1": 3003,
    "D2": 3004,
    "D3": 3005,
    "D4": 3006,
    "D5": 3007,
    "D6": 3008,
    "D7": 3009,
    "D8": 3010,
    "D9": 3011,
    # Data entry / FLIR buttons.
    "RCL": 3017,
    "ENTR": 3016,
    "WX": 3024,
}

# Momentary switches: key -> (command_id, pressed value). Release always sends 0.0.
# Values come from DCS World's F-16C clickable definitions
# (Cockpit/Scripts/command_defs.lua + Input/F-16C/joystick/default.lua):
#   DED_INC=3030 (+1), DED_DEC=3031 (-1), FLIR_INC=3025 (+1), FLIR_DEC=3026 (-1),
#   DCS_RTN=3032 (-1), DCS_SEQ=3033 (+1), DCS_UP=3034 (+1), DCS_DOWN=3035 (-1),
#   WARN_RESET=3029 (-1).
ICP_MOMENTARY: dict[str, tuple[int, float]] = {
    "DED_UP": (3030, 1.0),      # DED increment rocker, up (DED_INC)
    "DED_DN": (3031, -1.0),     # DED decrement rocker, down (DED_DEC)
    "FLIR_UP": (3025, 1.0),     # FLIR increment rocker, up (FLIR_INC)
    "FLIR_DN": (3026, -1.0),    # FLIR decrement rocker, down (FLIR_DEC)
    "DOB_RTN": (3032, -1.0),    # Data control switch, RTN (left)
    "DOB_SEQ": (3033, 1.0),     # Data control switch, SEQ (right)
    "DOB_UP": (3034, 1.0),      # Data control switch, up
    "DOB_DN": (3035, -1.0),     # Data control switch, down
    "WARN_RESET": (3029, -1.0), # DRIFT switch momentary WARN RESET (spring to NORM)
}

# Maintained multi-position switches: key -> (command_id, {position: command_value}).
ICP_SWITCHES: dict[str, tuple[int, dict[int, float]]] = {
    "FLIR_GAIN": (3027, {1: 1.0, 0: 0.0, -1: -1.0}),  # GAIN / LVL / AUTO
    "DRIFT": (3028, {1: 1.0, 0: 0.0}),                # DRIFT C/O / NORM
}

# Potentiometer knobs: key -> command_id. Send absolute 0.0..1.0 position.
ICP_KNOBS: dict[str, int] = {
    "SYM": 3022,       # HUD symbology brightness (draw arg 190)
    "BRT": 3023,       # HUD raster intensity (draw arg 191)
    "RET_DEPR": 3020,  # Reticle depression (draw arg 192)
    "CONT": 3021,      # HUD raster contrast (draw arg 193)
}

_BLANK_ROW = " " * DED_COLS

_MODE_INFO: dict[str, dict[str, str]] = {
    "en": {
        "info_none": (
            "F-16C Viper reads the ICP and DED straight from DCS's standard export data — no game patch and no display export are needed.\n"
            "Keep the mode on None (Base Export Only), click Apply Mode, then start a mission seated in the F-16C and open the browser page."
        ),
        "err_no_dcs": (
            "Please select a valid DCS World installation folder with the F-16C module installed."
        ),
    },
    "zh": {
        "info_none": (
            "F-16C Viper 直接通过 DCS 标准导出数据读取 ICP 与 DED，无需游戏补丁，也无需显示器导出。\n"
            "保持“无（仅基础导出脚本）”，点击应用模式，然后在 F-16C 座舱中开始任务并打开浏览器页面即可。"
        ),
        "err_no_dcs": (
            "请选择已安装 F-16C 模组的有效 DCS World 游戏目录。"
        ),
    },
}

F16C_METADATA = AircraftMetadata(
    aircraft_id=AIRCRAFT_ID,
    display_name="F-16C Viper",
    channels=(CHANNEL,),
    default_channel=CHANNEL,
    supported_modes=("none",),
    frontend_dir=_AIRCRAFT_ROOT / "frontend",
    frontend_entry="index.html",
    data_dir=_AIRCRAFT_ROOT / "data",
    lua_dir=_AIRCRAFT_ROOT / "lua",
    dcs_install_marker=Path("Mods") / "aircraft" / "F-16C" / "Cockpit" / "Scripts" / "devices.lua",
    mode_info=_MODE_INFO,
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Coerce ``value`` to a finite float, falling back to ``default``.

    Args:
        value: Raw JSON value from the Lua payload.
        default: Value returned when coercion fails or the result is NaN/inf.

    Returns:
        Finite float.
    """
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if result != result or result in (float("inf"), float("-inf")):
        return default
    return result


def _safe_str(value: Any) -> str:
    """Coerce a payload value to a string, mapping ``None`` to ``""``.

    Args:
        value: Raw JSON value.

    Returns:
        String representation.
    """
    return "" if value is None else str(value)


def normalize_ded_lines(raw_lines: Any) -> list[str]:
    """Coerce raw DED text rows into exactly ``DED_ROWS`` strings of ``DED_COLS`` chars.

    Args:
        raw_lines: ``ded.lines`` value from the F-16C Lua module (expected list of 5 strings).

    Returns:
        List of five fixed-width 24-character rows (padded with spaces / truncated).
    """
    out: list[str] = []
    for row in range(DED_ROWS):
        raw = raw_lines[row] if isinstance(raw_lines, list) and row < len(raw_lines) else ""
        out.append(_safe_str(raw)[:DED_COLS].ljust(DED_COLS))
    return out


def normalize_ded_fmt(raw_fmt: Any) -> list[str]:
    """Normalize DED format rows to five 24-character strings of ``' '``, ``'i'``, or ``'B'``.

    Args:
        raw_fmt: ``ded.fmt`` value from the F-16C Lua module.

    Returns:
        List of five format rows matching :func:`normalize_ded_lines` positions.
    """
    out: list[str] = []
    for row in range(DED_ROWS):
        raw = raw_fmt[row] if isinstance(raw_fmt, list) and row < len(raw_fmt) else ""
        cleaned = "".join(ch if ch in ("i", "B") else " " for ch in _safe_str(raw)[:DED_COLS])
        out.append(cleaned.ljust(DED_COLS))
    return out


def normalize_controls(raw_controls: Any) -> dict[str, Any]:
    """Normalize ICP switch/knob telemetry from the F-16C Lua module.

    Args:
        raw_controls: Optional ``controls`` dict emitted by the Lua module.

    Returns:
        Dict with ``drift``/``flir_gain`` snapped to -1/0/1 and knob positions in 0..1.
    """
    src = raw_controls if isinstance(raw_controls, dict) else {}

    def _tri(key: str) -> int:
        value = _safe_float(src.get(key), 0.0)
        if value > 0.5:
            return 1
        if value < -0.5:
            return -1
        return 0

    def _knob(key: str) -> float:
        return round(max(0.0, min(1.0, _safe_float(src.get(key), 0.0))), 3)

    return {
        "drift": _tri("drift"),
        "flir_gain": _tri("flir_gain"),
        "sym": _knob("sym"),
        "brt": _knob("brt"),
        "ret_depr": _knob("ret_depr"),
        "cont": _knob("cont"),
    }


def empty_state(*, connected: bool = False, dcs_aircraft: str = "") -> dict[str, Any]:
    """Build the blank F-16C state shown before the first telemetry packet arrives.

    Args:
        connected: Current DCS UDP link status.
        dcs_aircraft: Aircraft name currently reported by DCS (may be another module).

    Returns:
        JSON-serializable state dict with a blank 5x24 DED.
    """
    return {
        "type": "state",
        "connected": connected,
        "aircraft": dcs_aircraft,
        "dcs_aircraft": dcs_aircraft,
        "export_mode": "vanilla",
        "module": AIRCRAFT_ID,
        "seat": CHANNEL,
        "ded": {
            "page": "",
            "lines": [_BLANK_ROW] * DED_ROWS,
            "fmt": [_BLANK_ROW] * DED_ROWS,
        },
        "controls": normalize_controls(None),
    }


class F16CBackend(AircraftBackend):
    """Runtime telemetry and ICP command handler for the F-16C Viper."""

    def __init__(self, settings: RuntimeSettings, send_cmd: SendDcsCommandFn) -> None:
        """Initialize the F-16C backend with the core UDP command callback.

        Args:
            settings: Active runtime settings (kept for interface parity).
            send_cmd: Core callback dispatching raw DCS clickable actions.
        """
        self._settings = settings
        self._send_cmd = send_cmd
        self._subscribers: set[Callable[[str, dict[str, Any]], Any]] = set()
        self._latest_state: dict[str, dict[str, Any]] = {}
        self._connected: bool = False
        self._dcs_aircraft: str = ""
        self._font_ready: bool = False
        self._font_retry_at: float = 0.0

    def start(self) -> None:
        """Generate the DED matrix font from the local DCS install on startup."""
        self._ensure_font()

    def _ensure_font(self) -> None:
        """Ensure the locally generated DED font exists, retrying at most every 30s.

        The font is derived from the player's own DCS files, so it is never
        shipped in the repository. When no atlas is found the frontend falls
        back to a monospace font and we retry on the next state request (e.g.
        after the user picks a DCS Install folder in the launcher).
        """
        if self._font_ready:
            return
        now = time.monotonic()
        if self._font_retry_at and now < self._font_retry_at:
            return
        dcs_dir = ""
        try:
            dcs_dir = load_ui_preferences(self._settings.config_path).dcs_install_dir
        except Exception:
            logger.debug("Could not read launcher preferences for the DCS path", exc_info=True)
        if ensure_ded_font(F16C_METADATA.frontend_dir, dcs_install_dir=dcs_dir):
            self._font_ready = True
        else:
            self._font_retry_at = now + 30.0

    def subscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Register a listener notified whenever the F-16C state updates."""
        self._subscribers.add(callback)

    def unsubscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Unregister a previously registered state listener."""
        self._subscribers.discard(callback)

    @property
    def export_mode(self) -> str:
        """F-16C always runs on the vanilla export script."""
        return "vanilla"

    def refresh_saved_games(self, saved_games_dir: Path | None) -> None:
        """Retry font generation when launcher paths change; no other file state."""
        self._font_retry_at = 0.0
        self._ensure_font()
        return None

    def get_health_info(self) -> dict[str, Any]:
        """Return F-16C-specific diagnostics for ``/api/health``."""
        return {
            "export_mode": self.export_mode,
            "ded_indicator": DED_INDICATOR_ID,
            "ded_rows": DED_ROWS,
            "ded_cols": DED_COLS,
        }

    def get_channel_state(
        self,
        channel: str,
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> dict[str, Any]:
        """Return the latest rendered WebSocket payload for the F-16C pilot seat.

        Args:
            channel: Requested channel (only ``"pilot"`` exists for the F-16C).
            connected: Current overall DCS UDP link status.
            dcs_aircraft: Latest aircraft name reported on the DCS link.

        Returns:
            State snapshot for the frontend.
        """
        self._ensure_font()
        self._connected = connected
        if dcs_aircraft:
            self._dcs_aircraft = dcs_aircraft
        cached = self._latest_state.get(channel)
        if cached is not None:
            state = dict(cached)
            state["connected"] = connected
            state["aircraft"] = dcs_aircraft or self._dcs_aircraft
            state["dcs_aircraft"] = state["aircraft"]
            return state
        return empty_state(
            connected=connected,
            dcs_aircraft=dcs_aircraft or self._dcs_aircraft,
        )

    def handle_dcs_packet(
        self,
        payload: dict[str, Any],
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> None:
        """Process one decoded F-16C telemetry datagram from DCS.

        Args:
            payload: JSON payload emitted by ``aircraft/f16c/lua/f16c.lua``.
            connected: Current overall DCS link status.
            dcs_aircraft: Aircraft name reported by DCS.
        """
        seat = _safe_str(payload.get("seat", CHANNEL)) or CHANNEL
        if seat != CHANNEL:
            return
        self._connected = connected
        self._dcs_aircraft = dcs_aircraft or _safe_str(payload.get("aircraft"))
        state = self._process_payload(payload)
        self._latest_state[CHANNEL] = state
        for cb in list(self._subscribers):
            cb(CHANNEL, state)

    def _process_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Parse one F-16C Lua payload into the DED/ICP frontend state.

        Args:
            payload: Decoded JSON object from the Lua module.

        Returns:
            Rendered F-16C state dictionary.
        """
        raw_ded = payload.get("ded") if isinstance(payload.get("ded"), dict) else {}
        return {
            "type": "state",
            "connected": self._connected,
            "aircraft": self._dcs_aircraft,
            "dcs_aircraft": self._dcs_aircraft,
            "export_mode": "vanilla",
            "module": AIRCRAFT_ID,
            "seat": CHANNEL,
            "ded": {
                "page": _safe_str(raw_ded.get("page")),
                "lines": normalize_ded_lines(raw_ded.get("lines")),
                "fmt": normalize_ded_fmt(raw_ded.get("fmt")),
            },
            "controls": normalize_controls(payload.get("controls")),
        }

    # ------------------------------------------------------------------
    # Outbound ICP commands
    # ------------------------------------------------------------------
    def send_button(self, key: str, action: str) -> bool:
        """Send an ICP push button press or release to the UFC device.

        Args:
            key: Logical button name from :data:`ICP_BUTTONS` (e.g. ``COM1``, ``D5``).
            action: ``"press"`` (value 1.0) or ``"release"`` (value 0.0).

        Returns:
            True if the UDP packet was dispatched, False for unknown key.
        """
        cmd_id = ICP_BUTTONS.get(str(key).upper())
        if cmd_id is None:
            return False
        return self._send_cmd(UFC_DEVICE_ID, cmd_id, 1.0 if action == "press" else 0.0, 1)

    def send_momentary(self, key: str, action: str) -> bool:
        """Send a momentary ICP switch (rocker, dobber, WARN RESET).

        Momentary switches use one command with a signed pressed value and
        return to center with value 0.0 on release.

        Args:
            key: Switch name from :data:`ICP_MOMENTARY` (e.g. ``DED_UP``, ``DOB_RTN``).
            action: ``"press"`` or ``"release"``.

        Returns:
            True if the UDP packet was dispatched, False for unknown key.
        """
        spec = ICP_MOMENTARY.get(str(key).upper())
        if spec is None:
            return False
        cmd_id, press_value = spec
        return self._send_cmd(UFC_DEVICE_ID, cmd_id, press_value if action == "press" else 0.0, 1)

    def send_switch(self, control: str, value: Any) -> bool:
        """Set a maintained ICP discrete switch to a position.

        Args:
            control: Switch name from :data:`ICP_SWITCHES` (``FLIR_GAIN`` or ``DRIFT``).
            value: Position: ``FLIR_GAIN`` accepts -1 (AUTO), 0 (LVL), 1 (GAIN);
                ``DRIFT`` accepts 0 (NORM) or 1 (DRIFT C/O). WARN RESET is sent
                through :meth:`send_momentary` as a momentary action.

        Returns:
            True if the UDP packet was dispatched, False for unknown control/value.
        """
        spec = ICP_SWITCHES.get(str(control).upper())
        if spec is None:
            return False
        cmd_id, value_map = spec
        try:
            position = int(round(float(value)))
        except (TypeError, ValueError):
            return False
        cmd_value = value_map.get(position)
        if cmd_value is None:
            return False
        return self._send_cmd(UFC_DEVICE_ID, cmd_id, cmd_value, 1)

    def send_knob(self, knob: str, value: Any) -> bool:
        """Set an ICP potentiometer knob to an absolute 0..1 position.

        Args:
            knob: Knob name from :data:`ICP_KNOBS` (``SYM``, ``BRT``, ``CONT``, ``RET_DEPR``).
            value: Absolute knob position, clamped to 0.0..1.0.

        Returns:
            True if the UDP packet was dispatched, False for unknown knob.
        """
        cmd_id = ICP_KNOBS.get(str(knob).upper())
        if cmd_id is None:
            return False
        position = max(0.0, min(1.0, _safe_float(value, 0.0)))
        return self._send_cmd(UFC_DEVICE_ID, cmd_id, round(position, 4), 1)

    async def handle_ws_message(
        self,
        channel: str,
        msg: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        """Handle one browser WebSocket command for the F-16C ICP panel.

        Args:
            channel: Channel currently bound to the WebSocket (always ``"pilot"``).
            msg: Decoded JSON message from the frontend.

        Returns:
            Tuple ``(updated_channel, optional_direct_state)``.
        """
        msg_type = msg.get("type")

        if msg_type in ("select_channel", "select_seat"):
            requested = str(msg.get("channel") or msg.get("seat") or "")
            if requested == CHANNEL:
                return CHANNEL, self.get_channel_state(
                    CHANNEL, connected=self._connected, dcs_aircraft=self._dcs_aircraft
                )
            return channel, None

        if msg_type == "icp_button":
            key = str(msg.get("key", ""))
            action = str(msg.get("action", "tap"))
            if action in ("press", "release"):
                self.send_button(key, action)
            elif action == "tap":
                self.send_button(key, "press")
                await asyncio.sleep(0.06)
                self.send_button(key, "release")
            return channel, None

        if msg_type == "icp_momentary":
            key = str(msg.get("key", ""))
            action = str(msg.get("action", "tap"))
            if action in ("press", "release"):
                self.send_momentary(key, action)
            elif action == "tap":
                self.send_momentary(key, "press")
                await asyncio.sleep(0.06)
                self.send_momentary(key, "release")
            return channel, None

        if msg_type == "icp_switch":
            self.send_switch(str(msg.get("control", "")), msg.get("value"))
            return channel, None

        if msg_type == "icp_knob":
            self.send_knob(str(msg.get("knob", "")), msg.get("value"))
            return channel, None

        return channel, None


class F16CAircraftModule(AircraftModule):
    """Plugin definition registering the F-16C Viper with DCS GlassPad."""

    @property
    def metadata(self) -> AircraftMetadata:
        """Return static metadata for the F-16C Viper module."""
        return F16C_METADATA

    def matches_dcs_aircraft(self, aircraft_name: str) -> bool:
        """Return True if a DCS aircraft name belongs to the F-16C family."""
        return isinstance(aircraft_name, str) and "F-16" in aircraft_name

    def create_backend(
        self,
        settings: RuntimeSettings,
        send_cmd: SendDcsCommandFn,
    ) -> AircraftBackend:
        """Create a fresh ``F16CBackend`` bound to the shared UDP bridge."""
        return F16CBackend(settings, send_cmd)


def get_module() -> F16CAircraftModule:
    """Registry factory returning the F-16C Viper ``AircraftModule`` instance."""
    return F16CAircraftModule()
