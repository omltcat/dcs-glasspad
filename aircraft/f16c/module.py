"""F-16C Block 50 – Volfrax, single seat with three synchronized instruments."""
import asyncio
import json
import logging
import time
from pathlib import Path

from fastapi import WebSocketDisconnect
from backend.aircraft_base import AircraftBackend, AircraftMetadata, AircraftModule, DisplayExportSpec, ViewportDef
from backend.config import get_aircraft_dir, resolve_aircraft_data_file
from backend import dcs_manager
from . import commands, display
from .display import InstrumentFeed
from .ded import position_fields

ROOT = get_aircraft_dir("f16c")
EDGE_SUPPORT = hasattr(dcs_manager, "configure_edge")
LOG = logging.getLogger(__name__)


class NativeStrip(DisplayExportSpec):
    """Optional native window capture extension. No VDD or cockpit patch."""
    edge_plan = staticmethod(display.plan)
    edge_script = staticmethod(display.monitor_script)
    describe = staticmethod(display.describe)
    legacy_script = staticmethod(display.legacy_script)


class Viper(AircraftModule):
    metadata = AircraftMetadata(
        aircraft_id="f16c", display_name="F-16C Block 50 - Volfrax",
        channels=("pilot",), default_channel="pilot",
        supported_modes=("none", "display_export") if EDGE_SUPPORT else ("none",),
        frontend_dir=ROOT/"frontend", data_dir=ROOT/"data", lua_dir=ROOT/"lua",
        dcs_install_marker=Path("Mods/aircraft/F-16C/Cockpit/Scripts/clickabledata.lua"),
        display_export=NativeStrip(viewports=(
            ViewportDef("LEFT_MFCD", "left"), ViewportDef("RIGHT_MFCD", "right"),
            ViewportDef("EHSI", "ehsi"),
        )) if EDGE_SUPPORT else None,
        mode_info={
            "zh": {"app_title": "DCS GlassPad - Volfrax", "check_displays": "检查显示器",
                   "info_display": "单屏窗口导出 MFD 和 EHSI，无需虚拟显示器。请在 DCS 关闭时应用。"},
            "en": {"app_title": "DCS GlassPad - Volfrax", "check_displays": "Check displays",
                   "info_display": "Window capture for both MFDs and EHSI. Close DCS before applying."},
        },
    )

    @staticmethod
    def matches_dcs_aircraft(aircraft_name):
        return aircraft_name in ("F-16C_50", "F-16C")

    def create_backend(self, settings, send_cmd):
        return Panel(settings, send_cmd)


class Panel(AircraftBackend):
    require_match = True

    def __init__(self, settings, send_cmd):
        self.send = send_cmd
        self.fps = settings.display_export_live_feed_fps
        self.folder = Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        self.pages = json.loads(resolve_aircraft_data_file("f16c", "ded.json").read_text(encoding="utf8"))
        self.callbacks = set()
        self.payload = {}
        self.held = {}
        self.task = None
        self.selected = False
        self.rwr_frame = (0, [])
        self.last_packet = 0.0
        self.timeout = settings.dcs_timeout_sec

        self.textures = None

    def use_textures(self, get_pid, driver):
        """Select the supervised, local texture source before server startup."""
        from .texture import TextureSource
        if self.task or self.textures:
            raise RuntimeError("Choose the source before startup")
        self.textures = TextureSource(get_pid, driver)

    def set_selected(self, selected):
        """Only maintain the window for the active launcher selection."""
        self.selected = selected

    def start(self):
        if EDGE_SUPPORT and not self.textures:
            self.task = asyncio.create_task(self.watch())

    async def stop(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def watch(self):
        """Align only a matching dedicated window, including before telemetry starts."""
        while True:
            if self.selected and self.folder:
                try:
                    await asyncio.to_thread(self.check, self.folder)
                except (OSError, ValueError, KeyError):
                    LOG.debug("Display check failed", exc_info=True)
            await asyncio.sleep(1)

    @staticmethod
    def check(folder):
        if not display.layout(folder):
            return
        display.adapt_display(folder)
        InstrumentFeed(folder).check_window(align=True)

    def refresh_saved_games(self, saved_games_dir):
        self.folder = saved_games_dir

    def subscribe(self, callback):
        self.callbacks.add(callback)

    def unsubscribe(self, callback):
        self.callbacks.discard(callback)

    @property
    def export_mode(self):
        if self.textures:
            return "none"
        if self.folder and EDGE_SUPPORT and dcs_manager.is_display_export_installed(self.folder, "f16c"):
            return "display_export"
        return "none"

    def get_health_info(self):
        return {"export_mode": self.export_mode, "instrument_fps_target": self.fps,
                "instrument_source": "texture" if self.textures else "screen",
                "texture_status": self.textures.status if self.textures else None,
                "texture_frames": self.textures.published if self.textures else 0,
                "ded_pages": len(self.pages), "window_capture_supported": EDGE_SUPPORT}

    def handle_dcs_packet(self, payload, *, connected, dcs_aircraft):
        if not Viper.matches_dcs_aircraft(dcs_aircraft):
            return
        self.last_packet = time.monotonic()
        self.payload = dict(payload)
        entries = payload.get("ded")
        if isinstance(entries, list):
            self.payload["grid"] = position_fields(entries, self.pages)
        state = self.get_channel_state("pilot", connected=connected, dcs_aircraft=dcs_aircraft)
        for callback in tuple(self.callbacks):
            callback("pilot", state)

    def get_channel_state(self, channel, *, connected, dcs_aircraft):
        current = connected and Viper.matches_dcs_aircraft(dcs_aircraft)
        result = {**(self.payload if current else {}), "type": "f16c", "connected": current,
                "module": "f16c", "channel": "pilot", "native_strip": EDGE_SUPPORT or bool(self.textures)}

        # Never mirror a previous mission or a blocked sensor feed.
        result.pop("rwrImage", None)
        expires,tracks=self.rwr_frame
        if current and time.monotonic()<expires:
            from . import rwr
            rwr.apply(result,tracks)
        return result

    async def handle_ws_message(self, channel, msg):
        if msg.get("type") == "select_channel" and msg.get("channel") == "pilot":
            return channel, self.get_channel_state(channel, connected=time.monotonic()-self.last_packet < self.timeout,
                                                   dcs_aircraft=self.payload.get("aircraft"))
        if self.last_packet and time.monotonic() - self.last_packet < self.timeout:
            task = asyncio.current_task()
            if task not in self.held:
                self.held[task] = set()
                task.add_done_callback(lambda t: self.held.pop(t, None))
            commands.dispatch(msg, self.send, self.held[task])
        return channel, None

    def release_client(self, connected):
        """A transport loss must not leave an OSB or ICP key depressed."""
        held = self.held.pop(asyncio.current_task(), ())
        if connected:
            for key in held:
                self.send(*commands.MOMENTARY[key][:2], 0)

    async def stream_window(self, ws, connected):
        """Keep one strip in flight, even if the iPad cannot keep up."""

        frame_period = 1 / self.fps
        feed = self.textures.client() if self.textures else InstrumentFeed(self.folder or Path(), self.fps)
        deadline = 0.0
        last_insets = None
        try:
            while await asyncio.wait_for(ws.receive_text(), timeout=8) == "next":
                await asyncio.sleep(max(0, deadline - time.perf_counter()))
                started = time.perf_counter()
                if not self.textures:
                    feed.folder = self.folder
                if not connected() or (not self.textures and not self.folder):
                    if feed.session:
                        await asyncio.to_thread(feed.close)
                    frame = "WAITING FOR F-16C"
                else:
                    try:
                        frame = await asyncio.to_thread(feed.frame)
                    except (OSError, ValueError, KeyError):
                        await asyncio.to_thread(feed.close)
                        frame = "CHECK DIRECT SOURCE" if self.textures else "CHECK DISPLAY PROFILE"
                if isinstance(frame, bytes):
                    if last_insets != feed.insets:
                        last_insets = feed.insets
                        await ws.send_text("insets:%d,%d" % last_insets)
                    await ws.send_bytes(frame)
                else:
                    await ws.send_text(frame)
                    if frame != "unchanged":
                        feed.previous = None
                delay = frame_period if isinstance(frame, bytes) or frame == "unchanged" else 0.5
                if self.textures and delay == 0.5 and feed.session:
                    delay = 0.08
                # Preserve cadence across Windows timer rounding, but never build a backlog.
                if started - deadline >= delay:
                    deadline = started
                deadline += delay
        except WebSocketDisconnect:
            pass
        except asyncio.TimeoutError:
            await ws.close()
        finally:
            await asyncio.to_thread(feed.close)
