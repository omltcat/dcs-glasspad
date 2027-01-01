"""DCS GlassPad aircraft plugin for the C-130J-30 (CNI-MU & Autopilot/AFCS)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Callable

from aircraft.c130j.backend.commands import (
    AP_BUTTON_COMMANDS,
    AP_WHEEL_SPECS,
    CNI_COMMANDS,
    DEV_AP_INTERFACE,
    DEV_COPILOT_REF,
    DEV_PILOT_REF,
    REF_SELECT_VALUES,
    SEAT_DEVICE_IDS,
    VALID_SEATS,
    normalize_ap_state,
)
from aircraft.c130j.backend.display_probe import (
    C130J_VIEWPORT_KEYS,
    DisplayProbeManager,
    ProbeGroupOutcome,
)
from aircraft.c130j.backend.highlight_tracker import HighlightTracker
from aircraft.c130j.backend.patch import C130J_GAME_PATCH, REL_DEFS_PATH
from aircraft.c130j.backend.protocol import is_patched_frame, parse_cni_indication
from aircraft.c130j.backend.schema import PageMatchResult, PageSchemaStore
from backend.aircraft_base import (
    AircraftBackend,
    AircraftMetadata,
    AircraftModule,
    DisplayExportSpec,
    SendDcsCommandFn,
    ViewportDef,
)
from backend.config import (
    DEFAULT_DISPLAY_EXPORT_HEIGHT,
    DEFAULT_DISPLAY_EXPORT_WIDTH,
    DEFAULT_VDD_VIEWPORT_HEIGHT,
    DEFAULT_VDD_VIEWPORT_WIDTH,
    RuntimeSettings,
    resolve_aircraft_data_file,
)

AIRCRAFT_ID = "c130j"
_AIRCRAFT_ROOT = Path(__file__).resolve().parent.parent

# Soft rational tone curve that lifts DCS's dim cnibake output (G ~ 50-60)
# into bright cockpit green (G ~ 198-208) while pinning near-black noise to 0.
CNI_TONE_LUT = bytes(
    0
    if v <= 2
    else min(255, int(round(255.0 * (14.0 * (v / 255.0)) / (1.0 + 13.0 * (v / 255.0)))))
    for v in range(256)
)

C130J_DISPLAY_EXPORT = DisplayExportSpec(
    viewports=tuple(
        ViewportDef(lua_name=lua_name, channel=seat)
        for lua_name, seat in C130J_VIEWPORT_KEYS.items()
    ),
    default_overlay_width=DEFAULT_DISPLAY_EXPORT_WIDTH,
    default_overlay_height=DEFAULT_DISPLAY_EXPORT_HEIGHT,
    default_vdd_width=DEFAULT_VDD_VIEWPORT_WIDTH,
    default_vdd_height=DEFAULT_VDD_VIEWPORT_HEIGHT,
    tone_lift_lut=CNI_TONE_LUT,
)

_MODE_INFO: dict[str, dict[str, str]] = {
    "en": {
        "info_display": (
            "Reads text highlights from small viewport exports added to your screen, IC safe.\n"
            "A small display will show in the lower-right corner while flying the C-130J, unless using virtual display."
        ),
        "info_patch": (
            "Modifies one C-130J cockpit file so exact output state is achieved without adding anything to your screen.\n"
            "DCS updates will reset the patch (just click Apply again). May not pass Integrity Check in multiplayer."
        ),
        "err_no_dcs": (
            "Please select a valid DCS World installation folder with the C-130J module installed."
        ),
    },
    "zh": {
        "info_display": (
            "通过主屏幕右下角的小窗口读取高亮状态，保持绿盾且不影响其他机型。\n"
            "若不使用虚拟显示器，驾驶 C-130J 时，主屏幕右下角会出现一小块 CDU 画面。"
        ),
        "info_patch": (
            "修改一个 C-130J 座舱文件，无需在屏幕上显示小窗口即可 100% 精确同步所有高亮与字号。\n"
            "游戏更新或修复后会失效（重新点击应用即可），且严格联机服务器可能触发红盾。"
        ),
        "err_no_dcs": (
            "请选择已安装 C-130J 模组的有效 DCS World 游戏目录。"
        ),
    },
}

C130J_METADATA = AircraftMetadata(
    aircraft_id=AIRCRAFT_ID,
    display_name="C-130J-30",
    channels=VALID_SEATS,
    default_channel="pilot",
    supported_modes=("none", "display_export", "game_patch"),
    frontend_dir=_AIRCRAFT_ROOT / "frontend",
    frontend_entry="index.html",
    data_dir=_AIRCRAFT_ROOT / "data",
    lua_dir=_AIRCRAFT_ROOT / "lua",
    dcs_install_marker=REL_DEFS_PATH,
    display_export=C130J_DISPLAY_EXPORT,
    game_patch=C130J_GAME_PATCH,
    mode_info=_MODE_INFO,
)


class C130JBackend(AircraftBackend):
    """Runtime handler for C-130J-30 CNI-MU telemetry, highlights, and controls."""

    def __init__(
        self,
        settings: RuntimeSettings,
        send_cmd: SendDcsCommandFn,
        *,
        display_probe: DisplayProbeManager | None = None,
    ) -> None:
        """Initialize the C-130J schema store, highlight tracker, and optional display probe.

        Args:
            settings: Active server/display-export runtime settings.
            send_cmd: Core UDP bridge callback dispatching raw DCS commands.
            display_probe: Optional injected pixel probe manager (for offline tests).
        """
        self._settings = settings
        self._send_cmd = send_cmd
        self.schema = PageSchemaStore(resolve_aircraft_data_file(AIRCRAFT_ID, "cni_pages.json"))
        self.tracker = HighlightTracker(resolve_aircraft_data_file(AIRCRAFT_ID, "vanilla_defaults.json"))
        self._subscribers: set[Callable[[str, dict[str, Any]], Any]] = set()
        self._export_mode: str = "vanilla"
        self._connected: bool = False
        self._dcs_aircraft: str = ""
        self._latest_raw: dict[str, dict[str, Any]] = {}
        self._latest_match: dict[str, PageMatchResult] = {}
        self._latest_state: dict[str, dict[str, Any]] = {}

        if display_probe is not None:
            self._display_probe: DisplayProbeManager | None = display_probe
        elif sys.platform == "win32":
            self._display_probe = DisplayProbeManager(settings, self._handle_probe_results)
        else:
            self._display_probe = None

    def start(self) -> None:
        """Start the Display Export pixel probe background loop when available."""
        if self._display_probe is not None:
            self._display_probe.start()

    async def stop(self) -> None:
        """Stop the Display Export pixel probe loop cleanly."""
        if self._display_probe is not None:
            await self._display_probe.stop()

    def subscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Register a listener notified whenever a seat's rendered state updates."""
        self._subscribers.add(callback)

    def unsubscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        """Unregister a previously registered state listener."""
        self._subscribers.discard(callback)

    @property
    def export_mode(self) -> str:
        """Active export mode: ``"patched"``, ``"display_export"``, or ``"vanilla"``."""
        return self._export_mode

    def refresh_saved_games(self, saved_games_dir: Path | None) -> None:
        """Re-check Display Export installation and clear cached MonitorSetup rects."""
        if self._display_probe is None:
            return
        self._display_probe.refresh_config(saved_games_dir)
        if self._display_probe.enabled:
            for seat in list(self._latest_raw.keys()):
                self._process_seat_payload(seat, self._latest_raw[seat])

    def get_health_info(self) -> dict[str, Any]:
        """Return C-130J-specific diagnostics for ``/api/health``."""
        return {
            "export_mode": self._export_mode,
            "display_probe": self._display_probe.status if self._display_probe is not None else "disabled",
            "schema_pages": len(self.schema.pages),
        }

    def get_channel_state(
        self,
        channel: str,
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> dict[str, Any]:
        """Return the latest rendered WebSocket payload for a CNI-MU seat."""
        self._connected = connected
        if dcs_aircraft:
            self._dcs_aircraft = dcs_aircraft
        if channel in self._latest_state:
            state = dict(self._latest_state[channel])
            state["connected"] = connected
            return state
        return {
            "type": "state",
            "connected": connected,
            "aircraft": dcs_aircraft,
            "export_mode": self._export_mode,
            "seat": channel,
            "page_id": None,
            "page_title": "WAITING FOR DCS",
            "lights": {"exec": 0.0, "dspy": 0.0, "msg": 0.0, "fail": 0.0, "ofst": 0.0},
            "ap": normalize_ap_state(None),
            "elements": [],
            "toggle_groups": [],
        }

    def send_key(self, seat: str, key: str, action: str) -> bool:
        """Send a CNI-MU button press or release command to DCS."""
        if seat not in SEAT_DEVICE_IDS or key not in CNI_COMMANDS:
            return False
        cmd = CNI_COMMANDS[key]
        device_id = SEAT_DEVICE_IDS[seat]
        value = cmd.press_value if action == "press" else cmd.release_value
        return self._send_cmd(device_id, cmd.cmd_id, value, 1)

    def send_ap_button(self, seat: str, control: str, action: str) -> bool:
        """Send an Autopilot / REF / AFCS button press or release command to DCS."""
        if seat not in VALID_SEATS:
            return False
        spec = AP_BUTTON_COMMANDS.get(control)
        if spec is None:
            return False
        is_copilot = seat == "copilot"
        device_id = spec.copilot_dev if is_copilot else spec.pilot_dev
        cmd_id = spec.copilot_cmd if is_copilot else spec.pilot_cmd
        value = spec.press_value if action == "press" else spec.release_value
        return self._send_cmd(device_id, cmd_id, value, 1)

    def send_ap_switch(self, seat: str, control: str, value: Any) -> bool:
        """Send a discrete switch or selector state to the AP/REF/AFCS panels."""
        if seat not in VALID_SEATS:
            return False
        if control == "ref_select":
            target = REF_SELECT_VALUES.get(str(value).upper())
            if target is None:
                return False
            device_id = DEV_COPILOT_REF if seat == "copilot" else DEV_PILOT_REF
            return self._send_cmd(device_id, 3001, target, 1)
        if control == "afcs_eng_p":
            return self._send_cmd(DEV_AP_INTERFACE, 3011, 1.0 if bool(value) else -1.0, 1)
        if control == "afcs_eng_cp":
            return self._send_cmd(DEV_AP_INTERFACE, 3012, 1.0 if bool(value) else -1.0, 1)
        return False

    def send_ap_wheel(self, seat: str, wheel: str, delta: float = 0.0, count: int = 0) -> bool:
        """Send an encoder / thumbwheel step, burst, float delta, or absolute value to DCS."""
        if seat not in VALID_SEATS:
            return False
        spec = AP_WHEEL_SPECS.get(wheel)
        if spec is None:
            return False
        device_id = spec.copilot_dev if seat == "copilot" else spec.pilot_dev

        if spec.mode == "discrete_burst":
            if count == 0:
                return False
            sign = 1.0 if count > 0 else -1.0
            burst = min(15, abs(int(count)))
            return self._send_cmd(device_id, spec.cmd_id, sign * spec.step, burst)
        if spec.mode == "relative_float":
            if abs(delta) < 1e-6:
                return False
            clamped = max(-spec.max_abs, min(spec.max_abs, float(delta)))
            return self._send_cmd(device_id, spec.cmd_id, clamped, 1)
        if spec.mode == "bounded_abs":
            clamped = max(spec.min_val, min(spec.max_val, float(delta)))
            return self._send_cmd(device_id, spec.cmd_id, clamped, 1)
        return False

    def rebuild_seat(self, seat: str) -> dict[str, Any]:
        """Re-run schema matching and highlight resolution using the latest raw frame."""
        payload = self._latest_raw.get(seat)
        if not payload:
            return self.get_channel_state(seat, connected=self._connected, dcs_aircraft=self._dcs_aircraft)
        return self._process_seat_payload(seat, payload)

    def _emit_seat_update(self, seat: str, state: dict[str, Any]) -> None:
        """Notify all subscribed listeners of a refreshed seat state."""
        for cb in list(self._subscribers):
            cb(seat, state)

    def _infer_ctrl_suffix(self, seat: str, match: PageMatchResult) -> str | None:
        """Determine the active INAV side suffix (``"_p"`` / ``"_cp"``) for ``NAV_CTRL_*`` pages."""
        if match.page is None or match.page.page_name not in ("NAV_CTRL_1", "NAV_CTRL_2"):
            return None
        title_txt = next(
            (it.raw.text.upper() for it in match.aligned if it.raw.guid == "cni_title"),
            "",
        )
        if "INAV2" in title_txt:
            return "_cp"
        if "INAV1" in title_txt:
            return "_p"
        return "_cp" if seat == "copilot" else "_p"

    def _handle_probe_results(self, seat: str, outcomes: list[ProbeGroupOutcome]) -> None:
        """Apply consensus pixel proofs and soft pixel guesses onto ``HighlightTracker``."""
        match = self._latest_match.get(seat)
        if match is None or match.page is None:
            return
        page = match.page

        live_opts_by_gid: dict[str, list[tuple[int, str]]] = {}
        for item in match.aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                live_opts_by_gid.setdefault(tg["group_id"], []).append((opt_idx, item.raw.guid))

        changed = False
        for out in outcomes:
            entries = live_opts_by_gid.get(out.group_id)
            if not entries:
                continue
            ordered_opts = sorted(entries)
            cur_sig = tuple(g for _, g in ordered_opts)
            if cur_sig != out.signature and out.pair_both_guids is None:
                continue

            if out.pair_both_guids is not None:
                on_guid, off_guid = out.pair_both_guids
                if self.tracker.apply_pixel_pair_both_guids(
                    seat, page.page_name, out.group_id, on_guid, off_guid
                ):
                    changed = True
            elif out.proven and out.active_idxs is not None:
                if self.tracker.apply_pixel_proof(
                    seat,
                    page.page_name,
                    out.group_id,
                    out.kind,
                    ordered_opts,
                    out.active_idxs,
                ):
                    changed = True
            elif not out.proven and out.guess_idx is not None:
                if self.tracker.apply_pixel_guess(
                    seat, page.page_name, out.group_id, cur_sig, out.guess_idx
                ):
                    changed = True

        if changed:
            updated = self.rebuild_seat(seat)
            self._emit_seat_update(seat, updated)

    def _process_seat_payload(self, seat: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Parse one C-130J DCS JSON payload into a frontend-ready state dict."""
        raw_text = str(payload.get("raw", ""))
        raw_elements = parse_cni_indication(raw_text)
        patched_frame = is_patched_frame(raw_elements)
        probe_enabled = self._display_probe is not None and self._display_probe.enabled
        if patched_frame:
            mode = "patched"
        elif probe_enabled:
            mode = "display_export"
        else:
            mode = "vanilla"
        self._export_mode = mode
        match = self.schema.match_page(raw_elements)
        self._latest_match[seat] = match

        radios = payload.get("radios") if isinstance(payload.get("radios"), dict) else {}
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
        elements, toggle_groups = self.tracker.resolve_frame(seat, match, radios=radios, params=params)

        if self._display_probe is not None and not patched_frame and probe_enabled and match.page is not None:
            unresolved, rebuilt = self.tracker.get_unresolved_groups(seat, match)
            if rebuilt:
                self._display_probe.clear_page(seat, match.page.page_name)
            self._display_probe.submit_frame(
                seat,
                match.page,
                match.aligned,
                unresolved,
                prefer_ctrl_suffix=self._infer_ctrl_suffix(seat, match),
            )

        lights_raw = payload.get("lights") if isinstance(payload.get("lights"), dict) else {}
        lights = {
            k: round(float(lights_raw.get(k, 0.0) or 0.0), 3)
            for k in ("exec", "dspy", "msg", "fail", "ofst")
        }
        ap_state = normalize_ap_state(payload.get("ap"))

        page_id = match.page.page_name if match.page else None
        title_el = next((el["text"] for el in elements if el["guid"] == "cni_title"), page_id or "")

        state = {
            "type": "state",
            "connected": self._connected,
            "aircraft": self._dcs_aircraft,
            "export_mode": mode,
            "seat": seat,
            "page_id": page_id,
            "page_title": title_el,
            "lights": lights,
            "ap": ap_state,
            "elements": elements,
            "toggle_groups": toggle_groups,
        }
        self._latest_state[seat] = state
        return state

    def handle_dcs_packet(
        self,
        payload: dict[str, Any],
        *,
        connected: bool,
        dcs_aircraft: str,
    ) -> None:
        """Process one incoming C-130J telemetry datagram from DCS."""
        seat = payload.get("seat")
        if seat not in VALID_SEATS:
            return
        self._connected = connected
        self._dcs_aircraft = dcs_aircraft
        self._latest_raw[seat] = payload
        state = self._process_seat_payload(seat, payload)
        self._emit_seat_update(seat, state)

    async def handle_ws_message(
        self,
        channel: str,
        msg: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        """Handle one browser WebSocket command for the C-130J CNI-MU / AP panel."""
        msg_type = msg.get("type")

        if msg_type == "select_seat":
            seat = msg.get("seat")
            if seat in VALID_SEATS:
                return seat, self.get_channel_state(
                    seat, connected=self._connected, dcs_aircraft=self._dcs_aircraft
                )
            return channel, None

        if msg_type == "key":
            seat = str(msg.get("seat", channel))
            key = str(msg.get("key", ""))
            action = str(msg.get("action", "tap"))
            if action in ("press", "release"):
                self.send_key(seat, key, action)
            elif action == "tap":
                self.send_key(seat, key, "press")
                await asyncio.sleep(0.06)
                self.send_key(seat, key, "release")
            return channel, None

        if msg_type == "ap_button":
            seat = str(msg.get("seat", channel))
            control = str(msg.get("control", ""))
            action = str(msg.get("action", "tap"))
            if action in ("press", "release"):
                self.send_ap_button(seat, control, action)
            elif action == "tap":
                self.send_ap_button(seat, control, "press")
                if control != "afcs_pitch_ctr":
                    await asyncio.sleep(0.06)
                    self.send_ap_button(seat, control, "release")
            return channel, None

        if msg_type == "ap_switch":
            seat = str(msg.get("seat", channel))
            control = str(msg.get("control", ""))
            self.send_ap_switch(seat, control, msg.get("value"))
            return channel, None

        if msg_type == "ap_wheel":
            seat = str(msg.get("seat", channel))
            wheel = str(msg.get("wheel", ""))
            try:
                delta = float(msg.get("delta", 0.0) or 0.0)
            except (TypeError, ValueError):
                delta = 0.0
            try:
                count = int(msg.get("count", 0) or 0)
            except (TypeError, ValueError):
                count = 0
            self.send_ap_wheel(seat, wheel, delta=delta, count=count)
            return channel, None

        if msg_type == "calibrate_toggle":
            seat = msg.get("seat", channel)
            page_id = msg.get("page_id")
            group_id = msg.get("group_id")
            active_option_idx = msg.get("active_option_idx")
            active_guid = msg.get("active_guid")
            options = msg.get("options") or []
            if (
                seat in VALID_SEATS
                and isinstance(page_id, str)
                and isinstance(group_id, str)
                and isinstance(active_option_idx, int)
                and isinstance(active_guid, str)
            ):
                self.tracker.calibrate_toggle(
                    seat=seat,
                    page_name=page_id,
                    group_id=group_id,
                    active_option_idx=active_option_idx,
                    active_guid=active_guid,
                    options=options,
                )
                self._emit_seat_update(seat, self.rebuild_seat(seat))
            return channel, None

        if msg_type == "reset_calibration":
            seat = msg.get("seat", channel)
            page_id = msg.get("page_id")
            group_id = msg.get("group_id")
            group_guids = msg.get("group_guids")
            if seat in VALID_SEATS:
                self.tracker.reset_calibration(
                    seat=seat,
                    page_name=page_id if isinstance(page_id, str) else None,
                    group_id=group_id if isinstance(group_id, str) else None,
                    group_guids=group_guids if isinstance(group_guids, list) else None,
                )
                self._emit_seat_update(seat, self.rebuild_seat(seat))
            return channel, None

        return channel, None


class C130JAircraftModule(AircraftModule):
    """Plugin definition registering the C-130J-30 with DCS GlassPad."""

    @property
    def metadata(self) -> AircraftMetadata:
        """Return static metadata for the C-130J-30 module."""
        return C130J_METADATA

    def matches_dcs_aircraft(self, aircraft_name: str) -> bool:
        """Return True if a DCS aircraft name belongs to the C-130J family."""
        return "130" in aircraft_name

    def create_backend(
        self,
        settings: RuntimeSettings,
        send_cmd: SendDcsCommandFn,
    ) -> AircraftBackend:
        """Create a fresh ``C130JBackend`` bound to the shared UDP bridge."""
        return C130JBackend(settings, send_cmd)


def get_module() -> C130JAircraftModule:
    """Registry factory returning the C-130J-30 ``AircraftModule`` instance."""
    return C130JAircraftModule()
