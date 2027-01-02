"""Aircraft-agnostic FastAPI server hosting registered DCS GlassPad modules.

Loads all aircraft packages discovered under ``aircraft/``, serves each module's
frontend under ``/aircraft/<id>/``, and serves the active default aircraft on
``/`` (selectable via ``--aircraft``, ``config.ini``, or live from the GUI).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIR, RuntimeSettings, load_runtime_settings
from backend.dcs_bridge import DcsUdpBridge
from backend.registry import discover_aircraft, list_aircraft, resolve_aircraft_id
from backend.viewport_stream import ViewportStreamer

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_HTML_ASSET_RE = re.compile(
    r'(?P<attr>href|src)="(?P<url>(?:/|\./)[^"?#]+\.(?:css|js|html))(?:\?[^"]*)?"'
)
_JS_IMPORT_RE = re.compile(
    r'(?P<prefix>(?:^\s*import\s+|\bfrom\s+))(?P<quote>["\'])(?P<url>(?:\./|\.\./|/)[^"\'?#]+\.js)(?:\?[^"\']*)?(?P=quote)',
    re.MULTILINE,
)
_CSS_IMPORT_RE = re.compile(
    r'(?P<prefix>@import\s+(?:url\(\s*)?)(?P<quote>["\'])(?P<url>(?:\./|\.\./|/)[^"\'?#]+\.css)(?:\?[^"\']*)?(?P=quote)',
    re.IGNORECASE,
)
_NO_STORE_EXTS = (".js", ".css", ".html", ".json", ".svg")
_VERSION_SCAN_EXTS = (".js", ".css", ".html")


def _safe_version(value: str | None) -> str | None:
    """Return ``value`` only when it matches the safe cache-busting token format."""
    if value and _SAFE_VERSION_RE.match(value):
        return value
    return None


def _extract_version_param(query_bytes: bytes, key: str = "v") -> str | None:
    """Extract and validate a safe cache-busting query token from raw ASGI query bytes."""
    if not query_bytes:
        return None
    values = parse_qs(query_bytes.decode("latin1"), keep_blank_values=False).get(key)
    if not values:
        return None
    return _safe_version(values[0])


def _max_tree_mtime_ms(*dirs: Path) -> str:
    """Return the latest millisecond mtime across editable web files under ``dirs``."""
    latest_ns = 0
    for root_dir in dirs:
        if not root_dir.is_dir():
            continue
        for path in root_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in _VERSION_SCAN_EXTS:
                continue
            try:
                mtime_ns = path.stat().st_mtime_ns
            except OSError:
                continue
            if mtime_ns > latest_ns:
                latest_ns = mtime_ns
    return str(latest_ns // 1_000_000)


def _stamp_html_assets(html_path: Path, version: str) -> str:
    """Append or replace ``?v=<version>`` on local CSS, JS, and HTML references."""
    html = html_path.read_text(encoding="utf-8")
    return _HTML_ASSET_RE.sub(lambda m: f'{m.group("attr")}="{m.group("url")}?v={version}"', html)


def _stamp_js_imports(text: str, version: str) -> str:
    """Append or replace ``?v=<version>`` on static local ES module imports/re-exports."""
    return _JS_IMPORT_RE.sub(
        lambda m: f'{m.group("prefix")}{m.group("quote")}{m.group("url")}?v={version}{m.group("quote")}',
        text,
    )


def _stamp_css_imports(text: str, version: str) -> str:
    """Append or replace ``?v=<version>`` on local CSS ``@import`` statements."""
    return _CSS_IMPORT_RE.sub(
        lambda m: f'{m.group("prefix")}{m.group("quote")}{m.group("url")}?v={version}{m.group("quote")}',
        text,
    )


class ClientRegistry:
    """Tracks connected WebSocket clients together with their ``(aircraft_id, channel)``."""

    def __init__(self) -> None:
        """Initialize an empty client map."""
        self._clients: dict[WebSocket, tuple[str, str]] = {}

    def add(self, ws: WebSocket, aircraft_id: str, channel: str) -> None:
        """Register a connected WebSocket client."""
        self._clients[ws] = (aircraft_id, channel)

    def set_channel(self, ws: WebSocket, aircraft_id: str, channel: str) -> None:
        """Update the channel subscribed to by a connected client."""
        if ws in self._clients:
            self._clients[ws] = (aircraft_id, channel)

    def remove(self, ws: WebSocket) -> None:
        """Unregister a disconnected WebSocket client."""
        self._clients.pop(ws, None)

    async def broadcast_channel(
        self,
        aircraft_id: str,
        channel: str,
        state: dict[str, Any],
    ) -> None:
        """Push a state update to all clients watching ``(aircraft_id, channel)``."""
        target_key = (aircraft_id, channel)
        targets = [ws for ws, key in list(self._clients.items()) if key == target_key]
        for ws in targets:
            try:
                await ws.send_json(state)
            except Exception:
                self.remove(ws)

    async def broadcast_all(
        self,
        state_provider: Callable[[str, str], dict[str, Any]],
    ) -> None:
        """Push refreshed state snapshots to every connected client."""
        cache: dict[tuple[str, str], dict[str, Any]] = {}
        for ws, key in list(self._clients.items()):
            if key not in cache:
                cache[key] = state_provider(key[0], key[1])
            try:
                await ws.send_json(cache[key])
            except Exception:
                self.remove(ws)


def create_app(
    settings: RuntimeSettings | None = None,
    *,
    active_aircraft: str | None = None,
) -> FastAPI:
    """Construct and configure the multi-aircraft FastAPI application instance.

    Args:
        settings: Optional runtime network settings; falls back to ``config.ini``.
        active_aircraft: Optional aircraft ID served on ``/`` (overrides ``config.ini``).

    Returns:
        Configured FastAPI application ready for Uvicorn or ``TestClient``.

    Raises:
        ValueError: If the requested aircraft ID is not registered.
        RuntimeError: If no aircraft modules exist under ``aircraft/``.
    """
    active_settings = settings if settings is not None else load_runtime_settings()
    modules = discover_aircraft()
    initial_aircraft_id = resolve_aircraft_id(active_aircraft or active_settings.default_aircraft)

    bridge = DcsUdpBridge(modules=modules, settings=active_settings)
    streamer = ViewportStreamer(active_settings, modules=modules)
    registry = ClientRegistry()

    def _augment_state(state: dict[str, Any]) -> dict[str, Any]:
        """Attach server-controlled ``live_feed`` flag to outgoing WebSocket state."""
        return {**state, "live_feed": bool(app.state.live_feed)}

    def _state_for(aircraft_id: str, channel: str) -> dict[str, Any]:
        backend = bridge.get_backend(aircraft_id)
        return _augment_state(
            backend.get_channel_state(
                channel,
                connected=bridge.connected,
                dcs_aircraft=bridge.dcs_aircraft_name,
            )
        )

    def _set_live_feed(enabled: bool) -> None:
        """Toggle live viewport feed state and notify connected WebSocket clients."""
        new_val = bool(enabled)
        changed = bool(app.state.live_feed) != new_val
        app.state.live_feed = new_val
        streamer.set_enabled(new_val)
        if not changed:
            return
        loop: asyncio.AbstractEventLoop | None = getattr(app.state, "loop", None)
        if loop is None or loop.is_closed():
            return

        def _schedule() -> None:
            loop.create_task(registry.broadcast_all(_state_for))

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            _schedule()
        else:
            try:
                loop.call_soon_threadsafe(_schedule)
            except RuntimeError:
                pass

    def _set_active_aircraft(aircraft_id: str) -> str:
        """Switch the default aircraft served on ``/`` (thread-safe)."""
        resolved = resolve_aircraft_id(aircraft_id)
        app.state.active_aircraft = resolved
        for aid in modules:
            if notify := getattr(bridge.get_backend(aid), "set_selected", None):
                notify(aid == resolved)
        return resolved

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        loop = asyncio.get_running_loop()
        app.state.loop = loop
        await bridge.start()
        streamer.start()

        callbacks: dict[str, Callable[[str, dict[str, Any]], None]] = {}
        for aid in modules:
            def _make_cb(target_aid: str) -> Callable[[str, dict[str, Any]], None]:
                def _on_update(channel: str, state: dict[str, Any]) -> None:
                    loop.create_task(
                        registry.broadcast_channel(target_aid, channel, _augment_state(state))
                    )
                return _on_update

            cb = _make_cb(aid)
            callbacks[aid] = cb
            bridge.subscribe(aid, cb)

        try:
            yield
        finally:
            for aid, cb in callbacks.items():
                bridge.unsubscribe(aid, cb)
            await streamer.stop()
            await bridge.stop()
            app.state.loop = None

    app = FastAPI(title="DCS GlassPad", lifespan=lifespan)
    app.state.modules = modules
    app.state.bridge = bridge
    app.state.streamer = streamer
    app.state.registry = registry
    app.state.loop = None
    app.state.live_feed = bool(active_settings.display_export_live_feed)
    app.state.set_live_feed = _set_live_feed
    _set_active_aircraft(initial_aircraft_id)
    app.state.set_active_aircraft = _set_active_aircraft

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        """Return server status, active aircraft, DCS link state, and backend diagnostics."""
        aid = app.state.active_aircraft
        info: dict[str, Any] = {
            "status": "ok",
            "aircraft_id": aid,
            "available_aircraft": sorted(modules),
            "connected": bridge.connected,
            "dcs_aircraft": bridge.dcs_aircraft_name,
            "live_feed": bool(app.state.live_feed),
            "live_feed_status": streamer.status,
        }
        info.update(bridge.get_backend(aid).get_health_info())
        return info

    @app.get("/api/aircraft")
    async def aircraft_list() -> dict[str, Any]:
        """Return the active default aircraft and metadata for all registered modules."""
        return {
            "active_aircraft": app.state.active_aircraft,
            "available_aircraft": [
                {
                    "aircraft_id": m.metadata.aircraft_id,
                    "display_name": m.metadata.display_name,
                    "channels": list(m.metadata.channels),
                    "default_channel": m.metadata.default_channel,
                    "supported_modes": list(m.metadata.supported_modes),
                    "url": f"/aircraft/{m.metadata.aircraft_id}/",
                }
                for m in modules.values()
            ],
        }

    async def _viewport_snapshot_impl(aircraft_id: str, channel: str) -> Response:
        mod = modules.get(aircraft_id)
        if mod is None:
            return JSONResponse({"error": "unknown aircraft"}, status_code=404)
        if channel not in mod.metadata.channels:
            return JSONResponse({"error": "unknown channel"}, status_code=404)
        if not app.state.live_feed:
            return JSONResponse({"error": "live feed disabled"}, status_code=404)
        png = await asyncio.to_thread(streamer.capture_snapshot_png, aircraft_id, channel)
        if png is None:
            return JSONResponse({"error": "viewport unavailable"}, status_code=503)
        return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/aircraft/{aircraft_id}/viewport/{channel}.png")
    async def aircraft_viewport_snapshot(aircraft_id: str, channel: str) -> Response:
        """Return a brightness-lifted PNG snapshot for a specific aircraft channel."""
        return await _viewport_snapshot_impl(aircraft_id.strip().lower(), channel)

    @app.get("/api/viewport/{channel}.png")
    async def active_viewport_snapshot(channel: str) -> Response:
        """Return a brightness-lifted PNG snapshot for the active default aircraft."""
        return await _viewport_snapshot_impl(app.state.active_aircraft, channel)

    async def _handle_control_ws(ws: WebSocket, aircraft_id: str) -> None:
        mod = modules.get(aircraft_id)
        if mod is None:
            await ws.close(code=4404, reason="Unknown aircraft")
            return
        await ws.accept()
        backend = bridge.get_backend(aircraft_id)
        channel = mod.metadata.default_channel
        registry.add(ws, aircraft_id, channel)
        await ws.send_json(_state_for(aircraft_id, channel))

        try:
            while True:
                msg = await ws.receive_json()
                if not isinstance(msg, dict):
                    continue
                if getattr(backend, "require_match", False) and (
                    not bridge.connected or not mod.matches_dcs_aircraft(bridge.dcs_aircraft_name)
                ):
                    continue
                new_channel, direct_state = await backend.handle_ws_message(channel, msg)
                if new_channel != channel:
                    channel = new_channel
                    registry.set_channel(ws, aircraft_id, channel)
                if direct_state is not None:
                    await ws.send_json(_augment_state(direct_state))
        except WebSocketDisconnect:
            registry.remove(ws)
        except Exception:
            logger.exception("WebSocket handler error (aircraft=%s)", aircraft_id)
            registry.remove(ws)
        finally:
            # Allow a controller to release buttons owned by this WebSocket task.
            if cleanup := getattr(backend, "release_client", None):
                cleanup(bridge.connected and mod.matches_dcs_aircraft(bridge.dcs_aircraft_name))

    @app.websocket("/aircraft/{aircraft_id}/ws")
    async def aircraft_ws_endpoint(ws: WebSocket, aircraft_id: str) -> None:
        """Control and telemetry WebSocket scoped to one aircraft module."""
        await _handle_control_ws(ws, aircraft_id.strip().lower())

    @app.websocket("/ws")
    async def default_ws_endpoint(ws: WebSocket) -> None:
        """Control and telemetry WebSocket for the active default (or ``?aircraft=``) module."""
        requested = ws.query_params.get("aircraft")
        target_id = requested.strip().lower() if requested else app.state.active_aircraft
        await _handle_control_ws(ws, target_id)

    async def _handle_stream_ws(ws: WebSocket, aircraft_id: str) -> None:
        mod = modules.get(aircraft_id)
        if mod is None:
            await ws.close(code=4404, reason="Unknown aircraft")
            return
        await ws.accept()
        backend = bridge.get_backend(aircraft_id)
        if handler := getattr(backend, "stream_window", None):
            await handler(ws, lambda: bridge.connected and mod.matches_dcs_aircraft(bridge.dcs_aircraft_name))
            return
        await streamer.add_client(ws, aircraft_id, mod.metadata.default_channel)
        try:
            while True:
                msg = await ws.receive_json()
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") in ("select_channel", "select_seat"):
                    ch = msg.get("channel") or msg.get("seat")
                    if isinstance(ch, str):
                        await streamer.set_client_channel(ws, ch)
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.debug("Viewport stream WebSocket closed (aircraft=%s)", aircraft_id, exc_info=True)
        finally:
            streamer.remove_client(ws)

    @app.websocket("/aircraft/{aircraft_id}/ws/stream")
    async def aircraft_stream_endpoint(ws: WebSocket, aircraft_id: str) -> None:
        """Binary PNG viewport stream scoped to one aircraft module."""
        await _handle_stream_ws(ws, aircraft_id.strip().lower())

    @app.websocket("/ws/stream")
    async def default_stream_endpoint(ws: WebSocket) -> None:
        """Binary PNG viewport stream for the active default (or ``?aircraft=``) module."""
        requested = ws.query_params.get("aircraft")
        target_id = requested.strip().lower() if requested else app.state.active_aircraft
        await _handle_stream_ws(ws, target_id)

    class RevalidatingStaticFiles(StaticFiles):
        """StaticFiles subclass tuned for tablet/PWA cache reliability.

        Bundled ``.woff2`` fonts never change at runtime and stay cached long-term.
        Editable code and vector assets use ``no-store``; when a valid ``?v=<token>``
        query parameter is present on GET requests for ``.js`` or ``.css``, the token
        is propagated recursively into static ES imports and CSS ``@import`` rules so
        iPadOS WebKit invalidates the entire module graph together. Remaining static
        files (raster images/icons) use ``no-cache, must-revalidate``.
        """

        async def get_response(self, path: str, scope) -> Response:
            """Attach cache headers and propagate ``?v=`` into JS/CSS imports."""
            lower = path.lower()
            version = (
                _extract_version_param(scope.get("query_string", b""), "v")
                if scope.get("method", "GET") == "GET" and lower.endswith((".js", ".css"))
                else None
            )
            if version is not None:
                full_path, stat_result = self.lookup_path(path)
                if stat_result is not None and full_path:
                    raw = Path(full_path).read_text(encoding="utf-8")
                    if lower.endswith(".js"):
                        return Response(
                            content=_stamp_js_imports(raw, version),
                            media_type="text/javascript; charset=utf-8",
                            headers={"Cache-Control": "no-store"},
                        )
                    return Response(
                        content=_stamp_css_imports(raw, version),
                        media_type="text/css; charset=utf-8",
                        headers={"Cache-Control": "no-store"},
                    )

            response = await super().get_response(path, scope)
            if lower.endswith(".woff2"):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif lower.endswith(_NO_STORE_EXTS):
                response.headers["Cache-Control"] = "no-store"
            else:
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
            return response

    def _render_entry_html(request: Request, entry: Path, aircraft_frontend_dir: Path) -> HTMLResponse:
        """Render an aircraft entry HTML file with a propagated cache-busting token."""
        version = _safe_version(request.query_params.get("_r")) or _max_tree_mtime_ms(
            FRONTEND_DIR, aircraft_frontend_dir
        )
        return HTMLResponse(
            _stamp_html_assets(entry, version),
            headers={"Cache-Control": "no-store"},
        )

    # Mount per-aircraft static folders before shared root routes.
    for aid, mod in modules.items():
        if mod.metadata.frontend_dir.is_dir():
            app.mount(
                f"/aircraft/{aid}/static",
                RevalidatingStaticFiles(directory=str(mod.metadata.frontend_dir)),
                name=f"aircraft-static-{aid}",
            )

    if FRONTEND_DIR.is_dir():
        app.mount("/static", RevalidatingStaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/favicon.ico")
    async def favicon() -> Response:
        """Serve the multi-resolution website favicon from the root URL."""
        ico_path = FRONTEND_DIR / "favicon.ico"
        if ico_path.is_file():
            return FileResponse(ico_path, media_type="image/x-icon")
        return JSONResponse({"error": "favicon not found"}, status_code=404)

    @app.get("/apple-touch-icon.png")
    @app.get("/apple-touch-icon-precomposed.png")
    async def apple_touch_icon() -> Response:
        """Serve the 180x180 iPad/iOS home screen icon from root URLs."""
        icon_path = FRONTEND_DIR / "icons" / "apple-touch-icon.png"
        if icon_path.is_file():
            return FileResponse(icon_path, media_type="image/png")
        return JSONResponse({"error": "icon not found"}, status_code=404)

    @app.get("/aircraft/{aircraft_id}")
    @app.get("/aircraft/{aircraft_id}/")
    async def aircraft_index(request: Request, aircraft_id: str) -> Response:
        """Serve the frontend entry page for a specific registered aircraft."""
        mod = modules.get(aircraft_id.strip().lower())
        if mod is None:
            return JSONResponse({"error": "unknown aircraft"}, status_code=404)
        entry = mod.metadata.frontend_dir / mod.metadata.frontend_entry
        if not entry.is_file():
            return JSONResponse({"error": "frontend entry not found"}, status_code=404)
        return _render_entry_html(request, entry, mod.metadata.frontend_dir)

    @app.get("/")
    async def index(request: Request) -> HTMLResponse:
        """Serve the web interface for the currently active default aircraft."""
        mod = modules[app.state.active_aircraft]
        return _render_entry_html(
            request,
            mod.metadata.frontend_dir / mod.metadata.frontend_entry,
            mod.metadata.frontend_dir,
        )

    return app


app = create_app()


def _detect_lan_ips() -> list[str]:
    """Discover non-loopback IPv4 addresses suitable for tablet LAN access."""
    ips: list[str] = []
    for target in (("8.8.8.8", 80), ("10.255.255.255", 1)):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(target)
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except OSError:
            continue

    try:
        _, _, candidates = socket.gethostbyname_ex(socket.gethostname())
        for ip in candidates:
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    return ips


def _print_startup_banner(settings: RuntimeSettings, active_aircraft: str) -> None:
    """Print human-friendly startup details and URLs for players."""
    print("=" * 60)
    print("  DCS GlassPad Server")
    print("=" * 60)
    if settings.config_path is not None:
        print(f"  Config file : {settings.config_path}")
    else:
        print("  Config file : (built-in defaults; config.ini not found)")

    print(f"  Aircraft    : {active_aircraft} (available: {', '.join(sorted(discover_aircraft()))})")
    print(f"  Local URL   : http://127.0.0.1:{settings.http_port}")
    if settings.http_host in ("0.0.0.0", "::", ""):
        for ip in _detect_lan_ips():
            print(f"  Browser/LAN : http://{ip}:{settings.http_port}")
    elif not settings.http_host.startswith("127."):
        print(f"  Browser/LAN : http://{settings.http_host}:{settings.http_port}")

    print(f"  DCS -> App  : UDP {settings.dcs_recv_host}:{settings.dcs_recv_port}")
    print(f"  App -> DCS  : UDP {settings.dcs_send_host}:{settings.dcs_send_port}")
    print("=" * 60)
    print("  Keep this window open while flying. Press Ctrl+C to stop.")
    print("=" * 60)


def _pause_if_frozen_tty() -> None:
    """Wait for Enter on fatal startup errors when running as a double-clicked exe."""
    if getattr(sys, "frozen", False) and sys.stdin is not None and sys.stdin.isatty():
        try:
            input("Press Enter to exit...")
        except EOFError:
            pass


def main(argv: list[str] | None = None) -> None:
    """Parse CLI arguments, load ``config.ini``, and launch Uvicorn.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(description="DCS GlassPad server")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to a config.ini file (defaults to config.ini next to the executable).",
    )
    parser.add_argument(
        "-a",
        "--aircraft",
        "--module",
        dest="aircraft",
        type=str,
        default=None,
        help="Default aircraft ID to serve on '/' (e.g. c130j).",
    )
    parser.add_argument(
        "--list-aircraft",
        action="store_true",
        help="List all discovered aircraft modules and exit.",
    )
    args = parser.parse_args(argv)

    if args.list_aircraft:
        for mod in list_aircraft():
            print(f"{mod.metadata.aircraft_id}\t{mod.metadata.display_name}")
        return

    try:
        from backend.config import enable_high_dpi
        enable_high_dpi()
        settings = load_runtime_settings(args.config)
        fastapi_app = create_app(settings, active_aircraft=args.aircraft)
        _print_startup_banner(settings, fastapi_app.state.active_aircraft)
        # A windowed executable has no streams for the default Uvicorn formatter.
        log_options = {"log_config": None} if sys.stdout is None or sys.stderr is None else {}
        uvicorn.run(
            fastapi_app,
            host=settings.http_host,
            port=settings.http_port,
            reload=False,
            **log_options,
        )
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        logger.error("Server failed to start: %s", exc)
        _pause_if_frozen_tty()
        sys.exit(1)


if __name__ == "__main__":
    main()
