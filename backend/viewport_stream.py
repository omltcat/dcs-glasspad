"""Zero-dependency multi-aircraft live viewport capture and binary PNG streamer.

Captures exported DCS cockpit viewports defined by each aircraft's
``DisplayExportSpec`` using ``backend.screen_capture.Win32DcsCapturer``,
optionally applies that aircraft's 256-byte ``tone_lift_lut``, encodes fast
lossless PNG frames, and pushes changed frames over WebSocket only while at
least one client is watching.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import time
import zlib
from pathlib import Path

from fastapi import WebSocket

from backend.aircraft_base import AircraftModule
from backend.config import DEFAULT_LIVE_FEED_FPS, RuntimeSettings
from backend.registry import discover_aircraft
from backend.screen_capture import (
    ViewportRect,
    Win32DcsCapturer,
    find_monitor_setup_file,
    parse_monitor_setup_viewports,
)

logger = logging.getLogger(__name__)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Wrap one PNG chunk payload with its 4-byte length and CRC32 trailer."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_bgra_to_png(
    width: int,
    height: int,
    bgra: bytes | bytearray,
    *,
    tone_lut: bytes | None = None,
) -> bytes:
    """Encode a top-down 32-bit BGRA buffer into a lossless RGB PNG image.

    Args:
        width: Image width in pixels.
        height: Image height in pixels.
        bgra: Raw top-down BGRA bytes of length ``width * height * 4``.
        tone_lut: Optional 256-byte lookup table applied via ``bytes.translate()``
            to brighten dim cockpit viewport exports.

    Returns:
        Complete PNG file bytes ready to send over HTTP or binary WebSocket.
    """
    n_px = width * height
    if len(bgra) != n_px * 4:
        raise ValueError(f"Expected {n_px * 4} BGRA bytes for {width}x{height}, got {len(bgra)}")

    src = bytes(bgra)
    if tone_lut is not None and len(tone_lut) == 256:
        src = src.translate(tone_lut)

    rgb = bytearray(n_px * 3)
    rgb[0::3] = src[2::4]
    rgb[1::3] = src[1::4]
    rgb[2::3] = src[0::4]

    stride = width * 3
    raw_rows = b"".join(b"\x00" + bytes(rgb[row * stride : (row + 1) * stride]) for row in range(height))
    compressed = zlib.compress(raw_rows, level=1)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        _PNG_SIGNATURE
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def crop_bgra(bgra: bytes, src_w: int, src_h: int, rect: ViewportRect) -> bytes:
    """Slice a sub-rectangle from a top-down 32-bit BGRA buffer using row copies."""
    x0 = max(0, min(src_w, rect.x))
    y0 = max(0, min(src_h, rect.y))
    x1 = max(x0, min(src_w, rect.right))
    y1 = max(y0, min(src_h, rect.bottom))
    cw = x1 - x0
    ch = y1 - y0
    if cw <= 0 or ch <= 0:
        return b""

    src_stride = src_w * 4
    dst_stride = cw * 4
    out = bytearray(ch * dst_stride)
    for row in range(ch):
        s_off = (y0 + row) * src_stride + x0 * 4
        d_off = row * dst_stride
        out[d_off : d_off + dst_stride] = bgra[s_off : s_off + dst_stride]
    return bytes(out)


class ViewportStreamer:
    """Captures exported DCS viewports for any registered aircraft and streams PNGs."""

    def __init__(
        self,
        settings: RuntimeSettings,
        *,
        modules: dict[str, AircraftModule] | None = None,
        capturer: Win32DcsCapturer | None = None,
        enabled: bool | None = None,
    ) -> None:
        """Initialize the multi-aircraft viewport streamer without starting its loop.

        Args:
            settings: Active runtime settings (Saved Games path, FPS, flags).
            modules: Optional aircraft registry mapping (defaults to ``discover_aircraft()``).
            capturer: Optional injected capturer for offline testing.
            enabled: Optional override for initial enabled state; defaults to
                ``settings.display_export_live_feed``.
        """
        self._settings = settings
        self._modules: dict[str, AircraftModule] = (
            dict(modules) if modules is not None else dict(discover_aircraft())
        )
        self._capturer = capturer if capturer is not None else Win32DcsCapturer()
        self._enabled = bool(settings.display_export_live_feed if enabled is None else enabled)
        self._fps = max(1, int(settings.display_export_live_feed_fps or DEFAULT_LIVE_FEED_FPS))
        self._saved_games_dir: Path | None = (
            Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        )

        # MonitorSetup rect cache keyed by (aircraft_id, file_path, mtime, client_w, client_h).
        self._cached_mon_key: dict[str, tuple[str, float, int, int]] = {}
        self._cached_viewports: dict[str, dict[str, ViewportRect]] = {}

        # Map WebSocket -> (aircraft_id, channel)
        self._clients: dict[WebSocket, tuple[str, str]] = {}
        self._last_bgra: dict[tuple[str, str], bytes] = {}
        self._last_png: dict[tuple[str, str], bytes] = {}
        # (aircraft_id, channel) -> module-owned native (ReShade) provider
        self._native: dict[tuple[str, str], object] = {}
        self._last_stamp: dict[tuple[str, str], tuple[int, int, int]] = {}
        self._available: bool = False
        self._reason: str = ""
        self._status: str = "idle" if self._enabled else "disabled"

        self._task: asyncio.Task[None] | None = None
        self._wake_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = False

    def _signal_wake(self) -> None:
        """Wake the capture loop safely from either the event loop or GUI thread."""
        ev = self._wake_event
        loop = self._loop
        if ev is None or loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            ev.set()
        else:
            try:
                loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    @property
    def enabled(self) -> bool:
        """True when live viewport streaming is enabled by config or GUI."""
        return self._enabled

    @property
    def status(self) -> str:
        """Current streamer state: ``disabled``, ``idle``, ``streaming``, or ``unavailable``."""
        if not self._enabled:
            return "disabled"
        return self._status

    def set_enabled(self, enabled: bool) -> None:
        """Toggle live viewport streaming at runtime (thread-safe)."""
        new_val = bool(enabled)
        if self._enabled == new_val:
            return
        self._enabled = new_val
        if not new_val:
            self._status = "disabled"
            self._available = False
            self._reason = "Live feed disabled"
            self._last_bgra.clear()
            self._last_png.clear()
            self._close_native()
        else:
            self._status = "idle"
            self._reason = ""
        self._signal_wake()

    def refresh_config(self, saved_games_dir: Path | None = None) -> None:
        """Update the DCS Saved Games directory and clear cached MonitorSetup rects."""
        if saved_games_dir is not None:
            self._saved_games_dir = saved_games_dir
        self._cached_mon_key.clear()
        self._cached_viewports.clear()
        self._last_bgra.clear()
        self._last_png.clear()
        self._close_native()
        self._signal_wake()

    def start(self) -> None:
        """Start the background capture task on the running asyncio event loop."""
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._loop = asyncio.get_running_loop()
        self._wake_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="viewport-stream")

    async def stop(self) -> None:
        """Cancel and await the background capture task cleanly."""
        self._stopped = True
        self._signal_wake()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._close_native()
        self._loop = None

    def _normalize_channel(self, aircraft_id: str, channel: str | None) -> str | None:
        """Validate ``channel`` for ``aircraft_id``, falling back to its default channel."""
        mod = self._modules.get(aircraft_id)
        if mod is None:
            return None
        meta = mod.metadata
        if channel and channel in meta.channels:
            return channel
        return meta.default_channel

    async def add_client(self, ws: WebSocket, aircraft_id: str, channel: str | None = None) -> None:
        """Register a connected stream client for ``(aircraft_id, channel)``."""
        target_ch = self._normalize_channel(aircraft_id, channel)
        if target_ch is None:
            return
        self._clients[ws] = (aircraft_id, target_ch)
        try:
            await ws.send_json(
                {
                    "type": "stream_status",
                    "available": bool(self._enabled and self._available),
                    "reason": self._reason if self._enabled else "Live feed disabled",
                }
            )
            cached = (
                self._last_png.get((aircraft_id, target_ch))
                if (self._enabled and self._available)
                else None
            )
            if cached:
                await ws.send_bytes(cached)
        except Exception:
            self._clients.pop(ws, None)
            return
        self._signal_wake()

    async def set_client_channel(self, ws: WebSocket, channel: str) -> None:
        """Switch the display/seat channel viewed by a connected stream client."""
        entry = self._clients.get(ws)
        if entry is None:
            return
        aircraft_id = entry[0]
        mod = self._modules.get(aircraft_id)
        if mod is None or channel not in mod.metadata.channels:
            return
        self._clients[ws] = (aircraft_id, channel)
        cached = (
            self._last_png.get((aircraft_id, channel))
            if (self._enabled and self._available)
            else None
        )
        if cached:
            try:
                await ws.send_bytes(cached)
            except Exception:
                self._clients.pop(ws, None)
                return
        self._signal_wake()

    def remove_client(self, ws: WebSocket) -> None:
        """Unregister a disconnected stream WebSocket client."""
        self._clients.pop(ws, None)

    def _resolve_viewports(self, aircraft_id: str, client_w: int, client_h: int) -> dict[str, ViewportRect]:
        """Load and cache exported viewport rectangles for ``aircraft_id``."""
        mod = self._modules.get(aircraft_id)
        if mod is None or mod.metadata.display_export is None:
            return {}

        target = find_monitor_setup_file(self._saved_games_dir)
        if target is None:
            return {}

        try:
            mtime = target.stat().st_mtime
        except OSError:
            return {}

        cache_key = (str(target), mtime, client_w, client_h)
        if self._cached_mon_key.get(aircraft_id) == cache_key:
            return self._cached_viewports.get(aircraft_id, {})

        try:
            lua_text = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}

        rects = parse_monitor_setup_viewports(
            lua_text, client_w, client_h, mod.metadata.display_export.viewport_keys
        )
        self._cached_mon_key[aircraft_id] = cache_key
        self._cached_viewports[aircraft_id] = rects
        return rects

    def _native_provider(self, key: tuple[str, str]) -> object | None:
        """Return the module's native display provider for ``key``, opening it once."""
        aircraft_id, channel = key
        provider = self._native.get(key)
        if provider is not None:
            return provider
        mod = self._modules.get(aircraft_id)
        if mod is None or not getattr(mod.metadata, "native_capture", False):
            return None
        try:
            provider = mod.open_display(channel)
        except Exception:
            logger.exception("Native display open failed for %s/%s", aircraft_id, channel)
            return None
        if provider is not None:
            self._native[key] = provider
        return provider

    def _close_native(self) -> None:
        """Close every open native display provider and forget cached stamps."""
        for key, provider in list(self._native.items()):
            mod = self._modules.get(key[0])
            try:
                if mod is not None and hasattr(mod, "close_display"):
                    mod.close_display(key[1])
                else:
                    provider.close()
            except Exception:
                logger.debug("Closing native display %s failed", key, exc_info=True)
        self._native.clear()
        self._last_stamp.clear()

    def _capture_native(
        self,
        provider: object,
        key: tuple[str, str],
        *,
        force_encode: bool,
        update_cache: bool,
        wait_s: float = 0.0,
    ) -> tuple[str, bytes | None]:
        """Poll one ReShade subscription; encode only when a new frame arrives."""
        deadline = time.monotonic() + wait_s if wait_s > 0 else 0.0
        while True:
            status, image = provider.latest()
            if status == "ready" and image is not None:
                break
            if deadline <= 0 or status not in ("offline", "waiting", "missing"):
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        if status != "ready" or image is None:
            return status, None
        stamp = (image.width, image.height, image.stamp)
        if not force_encode and key in self._last_png and self._last_stamp.get(key) == stamp:
            return status, None
        png = image.png()
        if update_cache:
            self._last_stamp[key] = stamp
            self._last_png[key] = png
        return status, png

    def _capture_targets_once(
        self,
        targets: set[tuple[str, str]],
        *,
        force_encode: bool = False,
        update_cache: bool = True,
        wait_s: float = 0.0,
    ) -> tuple[str, str, dict[tuple[str, str], bytes | None]]:
        """Run one synchronous capture + optional PNG encode pass off the event loop."""
        frames: dict[tuple[str, str], bytes | None] = {}
        native_ready = 0
        native_status = ""
        remaining: set[tuple[str, str]] = set()

        for key in sorted(targets):
            provider = self._native_provider(key)
            if provider is None:
                remaining.add(key)
                continue
            status, png = self._capture_native(
                provider, key, force_encode=force_encode, update_cache=update_cache, wait_s=wait_s
            )
            native_status = status
            if status == "ready":
                native_ready += 1
                frames[key] = png
        if not remaining:
            if native_ready:
                return "streaming", "", frames
            return "unavailable", f"ReShade display {native_status or 'offline'}", {}

        dcs_info = self._capturer.find_dcs_client_rect()
        if dcs_info is None:
            return "unavailable", "DCS window not found or minimized", {}

        _hwnd, dcs_pid, client_rect = dcs_info
        clear_rects: dict[tuple[str, str], ViewportRect] = {}
        vp_cache_local: dict[str, dict[str, ViewportRect]] = {}

        for aircraft_id, channel in sorted(remaining):
            if aircraft_id not in vp_cache_local:
                vp_cache_local[aircraft_id] = self._resolve_viewports(
                    aircraft_id, client_rect.width, client_rect.height
                )
            rel = vp_cache_local[aircraft_id].get(channel)
            if rel is None:
                continue
            if (
                rel.x < 0
                or rel.y < 0
                or rel.right > client_rect.width
                or rel.bottom > client_rect.height
            ):
                continue
            screen_rect = ViewportRect(
                x=client_rect.x + rel.x,
                y=client_rect.y + rel.y,
                width=rel.width,
                height=rel.height,
            )
            if self._capturer.is_rect_occluded(screen_rect, dcs_pid):
                continue
            clear_rects[(aircraft_id, channel)] = screen_rect

        if not clear_rects:
            if native_ready:
                return "streaming", "", frames
            return "unavailable", "No visible exported viewports in MonitorSetup", {}

        union_x0 = min(r.x for r in clear_rects.values())
        union_y0 = min(r.y for r in clear_rects.values())
        union_x1 = max(r.right for r in clear_rects.values())
        union_y1 = max(r.bottom for r in clear_rects.values())
        union_rect = ViewportRect(union_x0, union_y0, union_x1 - union_x0, union_y1 - union_y0)

        union_bgra = self._capturer.capture_rect_bgra(union_rect)
        if union_bgra is None:
            if native_ready:
                return "streaming", "", frames
            return "unavailable", "Screen capture failed", {}

        screen_count = 0
        for key, s_rect in clear_rects.items():
            aircraft_id, _channel = key
            sub_rect = ViewportRect(
                x=s_rect.x - union_rect.x,
                y=s_rect.y - union_rect.y,
                width=s_rect.width,
                height=s_rect.height,
            )
            ch_bgra = crop_bgra(union_bgra, union_rect.width, union_rect.height, sub_rect)
            if not ch_bgra:
                continue

            if not force_encode and self._last_bgra.get(key) == ch_bgra and key in self._last_png:
                frames[key] = None
                screen_count += 1
                continue

            mod = self._modules.get(aircraft_id)
            spec = mod.metadata.display_export if mod is not None else None
            lut = spec.tone_lift_lut if spec is not None else None
            png = encode_bgra_to_png(s_rect.width, s_rect.height, ch_bgra, tone_lut=lut)
            if update_cache:
                self._last_bgra[key] = ch_bgra
                self._last_png[key] = png
            frames[key] = png
            screen_count += 1

        if not frames:
            if native_ready:
                return "streaming", "", {}
            return "unavailable", "Exported viewport crop was empty", {}
        if native_ready or screen_count:
            return "streaming", "", frames
        return "unavailable", "Exported viewport crop was empty", {}

    def capture_snapshot_png(self, aircraft_id: str, channel: str) -> bytes | None:
        """Capture and return a single fresh PNG snapshot for ``(aircraft_id, channel)``."""
        if not self._enabled:
            return None
        mod = self._modules.get(aircraft_id)
        if mod is None or channel not in mod.metadata.channels:
            return None
        key = (aircraft_id, channel)
        status, _reason, frames = self._capture_targets_once(
            {key}, force_encode=True, update_cache=False, wait_s=1.5
        )
        if status != "streaming":
            return None
        return frames.get(key)

    async def _broadcast_status(self, available: bool, reason: str) -> None:
        """Send a ``stream_status`` JSON notification to all connected stream clients."""
        payload = {"type": "stream_status", "available": available, "reason": reason}
        for ws in list(self._clients.keys()):
            try:
                await ws.send_json(payload)
            except Exception:
                self._clients.pop(ws, None)

    async def _broadcast_frame(self, key: tuple[str, str], png: bytes) -> None:
        """Send a binary PNG frame to all stream clients viewing ``key``."""
        targets = [ws for ws, client_key in list(self._clients.items()) if client_key == key]
        for ws in targets:
            try:
                await ws.send_bytes(png)
            except Exception:
                self._clients.pop(ws, None)

    async def _run_loop(self) -> None:
        """Sleep when idle and capture/push changed viewport PNG frames at target FPS."""
        assert self._wake_event is not None
        while not self._stopped:
            if not self._enabled or not self._clients:
                if self._native:
                    self._close_native()
                self._status = "idle" if self._enabled else "disabled"
                self._wake_event.clear()
                await self._wake_event.wait()
                continue

            t0 = time.monotonic()
            active_targets = set(self._clients.values())
            status, reason, frames = await asyncio.to_thread(
                self._capture_targets_once, active_targets
            )

            now_available = status == "streaming"
            was_available = self._available
            self._status = status
            self._available = now_available
            self._reason = reason

            if was_available != now_available:
                await self._broadcast_status(now_available, reason)

            if now_available:
                for key, png in frames.items():
                    payload = png if png is not None else (
                        self._last_png.get(key) if not was_available else None
                    )
                    if payload is not None:
                        await self._broadcast_frame(key, payload)

            elapsed = time.monotonic() - t0
            interval = 1.0 / self._fps
            sleep_sec = max(0.005, interval - elapsed)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                pass
