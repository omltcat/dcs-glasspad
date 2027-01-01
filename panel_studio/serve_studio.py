"""Serve Panel Studio on the local network with live Studio Pack discovery.

Provides URL parity with DCS GlassPad so aircraft skins and assets work
identically inside Panel Studio:
- ``/static/...``                → ``frontend/``
- ``/aircraft/<id>/static/...``  → ``aircraft/<id>/frontend/``
- ``/aircraft/<id>/studio/...``  → ``aircraft/<id>/studio/``
- ``/api/packs``                 → live list of available Studio Packs

All Studio Packs — including ``aircraft/_examples/`` — live under ``aircraft/``
and are discovered dynamically on each request. Folders starting with ``_``
without an ``__init__.py`` are ignored by GlassPad's runtime registry and
``build.py``.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
STUDIO_DIR = Path(__file__).resolve().parent
AIRCRAFT_ROOT = ROOT / "aircraft"

# Extensions allowed for pack, aircraft, and static asset routes.
ALLOWED_ASSET_EXTS = {
    ".html",
    ".js",
    ".css",
    ".json",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".woff",
    ".woff2",
    ".ico",
    ".webmanifest",
}

# Extensions allowed directly from the panel_studio/ workbench directory.
ALLOWED_STUDIO_EXTS = {".html", ".js", ".css", ".webmanifest"}

NO_CACHE_HEADERS = {"Cache-Control": "no-store"}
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


def _is_valid_aircraft_id(aircraft_id: str) -> bool:
    """Return True for valid aircraft or single-underscore template folder names.

    Allows template/WIP folders such as ``_examples`` while rejecting dunder
    directories (e.g. ``__pycache__``) and invalid identifiers.
    """
    return bool(aircraft_id) and aircraft_id.isidentifier() and not aircraft_id.startswith("__")


def _safe_file_response(
    base_dir: Path,
    rel_path: str,
    allowed_exts: set[str] = ALLOWED_ASSET_EXTS,
    *,
    version: str | None = None,
) -> Response:
    """Serve a file strictly contained inside ``base_dir`` with an allowed extension.

    Args:
        base_dir: Root directory the requested file must live beneath.
        rel_path: Relative URL path supplied by the route handler.
        allowed_exts: Permitted lowercase file suffixes including the leading dot.
        version: Optional validated cache-busting token propagated into JS/CSS imports.

    Returns:
        A ``FileResponse`` (or stamped ``Response``) with ``Cache-Control: no-store``,
        or a ``404`` JSON response.
    """
    if not base_dir.is_dir():
        return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_CACHE_HEADERS)

    clean_rel = rel_path.lstrip("/\\")
    if not clean_rel:
        return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_CACHE_HEADERS)

    resolved_base = base_dir.resolve()
    try:
        target = (resolved_base / clean_rel).resolve()
    except OSError:
        return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_CACHE_HEADERS)

    # Reject path traversal outside the allowed directory and non-allowlisted extensions.
    if not target.is_relative_to(resolved_base):
        return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_CACHE_HEADERS)
    suffix = target.suffix.lower()
    if not target.is_file() or suffix not in allowed_exts:
        return JSONResponse({"error": "Not found"}, status_code=404, headers=NO_CACHE_HEADERS)

    if version is not None and suffix in (".js", ".css"):
        raw = target.read_text(encoding="utf-8")
        if suffix == ".js":
            return Response(
                content=_stamp_js_imports(raw, version),
                media_type="text/javascript; charset=utf-8",
                headers=NO_CACHE_HEADERS,
            )
        return Response(
            content=_stamp_css_imports(raw, version),
            media_type="text/css; charset=utf-8",
            headers=NO_CACHE_HEADERS,
        )

    return FileResponse(target, headers=NO_CACHE_HEADERS)


def _read_pack_summary(
    pack_id: str,
    manifest_path: Path,
    base_url: str,
    manifest_url: str,
) -> dict[str, Any]:
    """Read basic pack metadata for ``GET /api/packs`` without crashing on bad JSON.

    Args:
        pack_id: Aircraft or template folder name under ``aircraft/``.
        manifest_path: Filesystem path to ``studio/pack.json``.
        base_url: HTTP base URL ending with ``/`` used for relative URL resolution.
        manifest_url: HTTP URL serving ``pack.json``.

    Returns:
        Summary dictionary describing the pack (with ``"error"`` when unreadable).
    """
    summary: dict[str, Any] = {
        "id": pack_id,
        "name": pack_id,
        "kind": "aircraft",
        "baseUrl": base_url,
        "manifestUrl": manifest_url,
    }
    try:
        raw = manifest_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        summary["error"] = f"Invalid pack.json: {exc}"
        return summary

    if not isinstance(data, dict):
        summary["error"] = "pack.json root must be a JSON object."
        return summary

    name = data.get("name")
    if isinstance(name, str) and name.strip():
        summary["name"] = name.strip()

    if data.get("kind") == "example":
        summary["kind"] = "example"
    return summary


def discover_packs(aircraft_root: Path = AIRCRAFT_ROOT) -> list[dict[str, Any]]:
    """Scan ``aircraft/*/studio/pack.json`` on demand.

    Packs declaring ``"kind": "example"`` are sorted first, followed by
    aircraft module packs in alphabetical order.

    Args:
        aircraft_root: Root directory containing aircraft and template folders.

    Returns:
        Ordered list of discovered pack summary dictionaries.
    """
    packs: list[dict[str, Any]] = []

    if aircraft_root.is_dir():
        for child in aircraft_root.iterdir():
            if not child.is_dir() or not _is_valid_aircraft_id(child.name):
                continue
            manifest_path = child / "studio" / "pack.json"
            if not manifest_path.is_file():
                continue
            aid = child.name
            packs.append(
                _read_pack_summary(
                    pack_id=aid,
                    manifest_path=manifest_path,
                    base_url=f"/aircraft/{aid}/studio/",
                    manifest_url=f"/aircraft/{aid}/studio/pack.json",
                )
            )

    packs.sort(key=lambda p: (0 if p["kind"] == "example" else 1, str(p["id"]).lower()))
    return packs


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles wrapper that disables browser caching during skin iteration.

    When ``?v=<token>`` is present on a GET request for ``.js`` or ``.css``, the
    token is propagated recursively into static ES imports and CSS ``@import``s.
    """

    async def get_response(self, path: str, scope) -> Response:
        """Attach ``Cache-Control: no-store`` and propagate ``?v=`` into JS/CSS."""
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
                        headers=NO_CACHE_HEADERS,
                    )
                return Response(
                    content=_stamp_css_imports(raw, version),
                    media_type="text/css; charset=utf-8",
                    headers=NO_CACHE_HEADERS,
                )

        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store"
        return response


class StudioFiles(NoCacheStaticFiles):
    """Serve browser files from ``panel_studio/`` without exposing Python, docs, or types."""

    def __init__(self, *, directory: str, frontend_dir: Path, aircraft_root: Path) -> None:
        """Initialize with asset roots used for automatic HTML cache-busting."""
        super().__init__(directory=directory)
        self._studio_dir = Path(directory)
        self._frontend_dir = frontend_dir
        self._aircraft_root = aircraft_root

    def lookup_path(self, path: str):
        """Resolve a requested path within the studio directory.

        Args:
            path: Relative URL path supplied by Starlette.

        Returns:
            The resolved path and file metadata, or a missing-file result.
        """
        if path in ("", "."):
            path = "index.html"
        if Path(path).suffix.lower() not in ALLOWED_STUDIO_EXTS:
            return "", None
        return super().lookup_path(path)

    async def get_response(self, path: str, scope) -> Response:
        """Stamp HTML asset and iframe links on GET requests so iPad caches break together."""
        method = scope.get("method", "GET")
        resolved_path, stat_result = self.lookup_path(path)
        if (
            method == "GET"
            and stat_result is not None
            and resolved_path
            and resolved_path.lower().endswith(".html")
        ):
            qs = scope.get("query_string", b"")
            version = (
                _extract_version_param(qs, "_r")
                or _extract_version_param(qs, "v")
                or _max_tree_mtime_ms(self._studio_dir, self._frontend_dir)
            )
            return HTMLResponse(_stamp_html_assets(Path(resolved_path), version), headers=NO_CACHE_HEADERS)
        return await super().get_response(path, scope)


def create_studio_app(
    aircraft_root: Path = AIRCRAFT_ROOT,
    studio_dir: Path = STUDIO_DIR,
    frontend_dir: Path = ROOT / "frontend",
) -> Starlette:
    """Create the Panel Studio Starlette application.

    Accepting directory overrides lets tests verify dynamic pack discovery
    and security checks against temporary directories without touching the repo.

    Args:
        aircraft_root: Root directory scanned for ``<id>/studio/pack.json`` and ``<id>/frontend/``.
        studio_dir: Directory containing the Panel Studio web shell.
        frontend_dir: Shared ``frontend/`` directory mounted at ``/static``.

    Returns:
        Configured Starlette application ready for Uvicorn or ``TestClient``.
    """

    async def api_packs(_request: Request) -> Response:
        """Return all currently discovered Studio Packs under ``aircraft/``."""
        return JSONResponse(
            {"packs": discover_packs(aircraft_root=aircraft_root)},
            headers=NO_CACHE_HEADERS,
        )

    async def serve_aircraft_static(request: Request) -> Response:
        """Serve production aircraft frontend assets at ``/aircraft/<id>/static/...``."""
        aid = request.path_params["aid"]
        rel_path = request.path_params["rel_path"]
        if not _is_valid_aircraft_id(aid):
            return JSONResponse({"error": "Invalid aircraft id"}, status_code=404, headers=NO_CACHE_HEADERS)
        version = _safe_version(request.query_params.get("v"))
        return _safe_file_response(aircraft_root / aid / "frontend", rel_path, version=version)

    async def serve_aircraft_studio(request: Request) -> Response:
        """Serve developer-only Studio Pack files at ``/aircraft/<id>/studio/...``."""
        aid = request.path_params["aid"]
        rel_path = request.path_params["rel_path"]
        if not _is_valid_aircraft_id(aid):
            return JSONResponse({"error": "Invalid aircraft id"}, status_code=404, headers=NO_CACHE_HEADERS)
        version = _safe_version(request.query_params.get("v"))
        return _safe_file_response(aircraft_root / aid / "studio", rel_path, version=version)

    routes = [
        Route("/api/packs", api_packs, methods=["GET"]),
        Route("/aircraft/{aid}/static/{rel_path:path}", serve_aircraft_static, methods=["GET"]),
        Route("/aircraft/{aid}/studio/{rel_path:path}", serve_aircraft_studio, methods=["GET"]),
        Mount("/static", app=NoCacheStaticFiles(directory=str(frontend_dir)), name="static"),
        Mount(
            "/",
            app=StudioFiles(
                directory=str(studio_dir),
                frontend_dir=frontend_dir,
                aircraft_root=aircraft_root,
            ),
            name="studio",
        ),
    ]
    return Starlette(routes=routes)


app = create_studio_app()


def main() -> None:
    """Parse CLI arguments and launch the local Panel Studio HTTP server."""
    parser = argparse.ArgumentParser(description="Serve DCS GlassPad Panel Studio.")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0).")
    parser.add_argument("--port", type=int, default=8130, help="HTTP port (default: 8130).")
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
