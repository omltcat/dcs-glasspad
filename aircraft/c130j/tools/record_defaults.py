"""Record ground-truth C-130J CNI-MU Hot Start toggle defaults from patched DCS.

Start a Hot Start mission in DCS with the optional ``definitions.lua`` patch
enabled (via ``tools\\patch_dcs_c130j.bat``), then run this script and click
through CNI-MU pages in the cockpit or on your iPad. Every toggle group whose
live state is proven by ``patched_guid`` is saved into
``data/vanilla_defaults.json`` so Vanilla (unpatched, IC-safe) mode starts with
accurate initial guesses.

Run with the ``dcs-web-export`` conda environment:
    python tools/record_defaults.py
    python tools/record_defaults.py --status
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from aircraft.c130j.backend.commands import VALID_SEATS
from aircraft.c130j.backend.highlight_tracker import HighlightTracker
from aircraft.c130j.backend.protocol import is_patched_frame, parse_cni_indication as parse_list_indication
from aircraft.c130j.backend.schema import CompiledPage, PageSchemaStore
from backend.config import load_runtime_settings, resolve_aircraft_data_file

SCHEMA_PATH = resolve_aircraft_data_file("c130j", "cni_pages.json")
VANILLA_DEFAULTS_PATH = resolve_aircraft_data_file("c130j", "vanilla_defaults.json")


def _pages_with_ambiguous_toggles(schema: PageSchemaStore) -> dict[str, list[str]]:
    """Collect schema pages that contain toggle groups lacking external DCS links.

    Args:
        schema: Loaded C-130J CNI-MU page schema store.

    Returns:
        Mapping ``page_name -> [group_id, ...]`` for non-externally-linked groups.
    """
    out: dict[str, list[str]] = {}
    for page in schema.pages:
        groups = [
            gid
            for gid, grp in page.toggle_groups.items()
            if not grp.get("external_links")
        ]
        if groups:
            out[page.page_name] = groups
    return out


def _extract_group_default(group: dict[str, Any]) -> dict[str, Any] | None:
    """Extract a JSON default entry dict from a patched-proven toggle group.

    Handles single-active groups as well as multi-active groups where DCS
    highlights two options simultaneously (e.g. ``LEG_DETAIL_2`` ``DEF`` + ``CP``).

    Args:
        group: Resolved toggle group dict from ``HighlightTracker.resolve_frame()``.

    Returns:
        Entry dict containing ``active_option_idx``, ``label`` (and
        ``active_option_idxs`` when multiple options are active), or ``None``
        when the group should be skipped.
    """
    if not group.get("proven") or group.get("source") != "patched_guid":
        return None
    opts = group.get("options") or []
    if not opts:
        return None

    kind = group.get("kind")
    if kind == "pair":
        opt0 = opts[0]
        is_on = opt0.get("active") is True
        return {
            "active_option_idx": 0 if is_on else -1,
            "label": str(opt0.get("text", "")).strip(),
        }

    active_opts = sorted(
        (opt for opt in opts if opt.get("active") is True),
        key=lambda o: int(o["option_idx"]),
    )
    if len(active_opts) == 1:
        opt = active_opts[0]
        return {
            "active_option_idx": int(opt["option_idx"]),
            "label": str(opt.get("text", "")).strip(),
        }
    if len(active_opts) > 1:
        return {
            "active_option_idx": int(active_opts[0]["option_idx"]),
            "active_option_idxs": [int(o["option_idx"]) for o in active_opts],
            "label": "+".join(str(o.get("text", "")).strip() for o in active_opts),
        }
    return None


class DefaultsRecorder:
    """Accumulates and atomically persists recorded Hot Start toggle defaults."""

    def __init__(
        self,
        output_path: Path,
        schema: PageSchemaStore,
        *,
        overwrite: bool = False,
        profile: str = "hot_start",
        debug: bool = False,
    ) -> None:
        """Initialize the recorder and load any existing defaults file.

        Args:
            output_path: Destination JSON file path (e.g. ``data/vanilla_defaults.json``).
            schema: Loaded page schema store for coverage reporting.
            overwrite: When True, later frames replace already-recorded entries.
            profile: Profile label saved in the JSON metadata header.
            debug: When True, print compact per-page group diagnostics when pages change.
        """
        self.output_path = output_path
        self.schema = schema
        self.overwrite = overwrite
        self.profile = profile
        self.debug = debug
        self.target_pages = _pages_with_ambiguous_toggles(schema)
        self.pages: dict[str, dict[str, dict[str, Any]]] = {}
        self._warned_vanilla = False
        self._last_debug_page: str | None = None
        self.load()

    def load(self) -> None:
        """Load existing recorded entries from ``output_path`` if present."""
        if not self.output_path.exists():
            return
        try:
            raw = json.loads(self.output_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] Could not read existing {self.output_path}: {exc}")
            return
        if isinstance(raw, dict) and isinstance(raw.get("pages"), dict):
            self.pages = {
                str(pname): dict(grps)
                for pname, grps in raw["pages"].items()
                if isinstance(grps, dict)
            }

    def save_atomic(self) -> None:
        """Atomically persist all recorded defaults using a temporary file swap."""
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "profile": self.profile,
            "pages": {pname: self.pages[pname] for pname in sorted(self.pages)},
        }
        tmp_path = self.output_path.with_suffix(self.output_path.suffix + ".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp_path, self.output_path)

    def record_frame(
        self,
        page_name: str | None,
        export_mode: str,
        toggle_groups: list[dict[str, Any]],
    ) -> list[tuple[str, int, str]]:
        """Process one rendered CNI-MU frame and save any newly proven defaults.

        Args:
            page_name: Matched schema page identifier (e.g. ``"NAV_CTRL_1"``).
            export_mode: Detected frame mode (``"patched"`` or ``"vanilla"``).
            toggle_groups: Resolved toggle group dicts from ``HighlightTracker``.

        Returns:
            List of ``(group_id, active_option_idx, label)`` entries newly saved.
        """
        if self.debug and page_name != self._last_debug_page:
            self._last_debug_page = page_name
            dbg_groups = [
                (
                    g.get("group_id"),
                    g.get("proven"),
                    g.get("source"),
                    [(o.get("option_idx"), o.get("text"), o.get("active")) for o in (g.get("options") or [])],
                )
                for g in toggle_groups
            ]
            print(f"[DEBUG] page={page_name} mode={export_mode} groups={dbg_groups}")

        if export_mode != "patched":
            if not self._warned_vanilla:
                self._warned_vanilla = True
                print(
                    "[WARN] Received VANILLA frames — skipping recording.\n"
                    "       Run tools\\patch_dcs_c130j.bat first so DCS reports exact ground-truth states."
                )
            return []

        if not page_name:
            return []

        page_bucket = self.pages.setdefault(page_name, {})
        updated: list[tuple[str, int, str]] = []
        for grp in toggle_groups:
            gid = str(grp.get("group_id", ""))
            if not gid:
                continue
            if not self.overwrite and gid in page_bucket:
                continue
            new_entry = _extract_group_default(grp)
            if new_entry is None:
                continue
            if page_bucket.get(gid) == new_entry:
                continue
            page_bucket[gid] = new_entry
            updated.append((gid, int(new_entry["active_option_idx"]), str(new_entry["label"])))

        if not page_bucket:
            self.pages.pop(page_name, None)

        if updated:
            self.save_atomic()
            summary = ", ".join(
                f"{gid}={label or active_idx}" for gid, active_idx, label in updated
            )
            covered_pages = sum(1 for p in self.target_pages if p in self.pages)
            print(
                f"[SAVED] {page_name}: {summary}  "
                f"({covered_pages}/{len(self.target_pages)} toggle pages)"
            )
        return updated

    def format_status(self, max_missing: int = 25) -> str:
        """Build a human-readable coverage summary against the schema.

        Args:
            max_missing: Maximum number of unvisited page names to list.

        Returns:
            Formatted multi-line status string.
        """
        total_groups = sum(len(grps) for grps in self.pages.values())
        covered_target = [p for p in sorted(self.target_pages) if p in self.pages]
        missing_target = [p for p in sorted(self.target_pages) if p not in self.pages]
        lines = [
            f"Defaults file: {self.output_path}",
            f"Recorded: {len(self.pages)} pages ({total_groups} toggle groups)",
            f"Non-external toggle page coverage: {len(covered_target)}/{len(self.target_pages)}",
        ]
        if missing_target:
            shown = ", ".join(missing_target[:max_missing])
            extra = f" ... (+{len(missing_target) - max_missing} more)" if len(missing_target) > max_missing else ""
            lines.append(f"Unvisited pages: {shown}{extra}")
        return "\n".join(lines)


async def _run_ws_mode(
    recorder: DefaultsRecorder,
    schema: PageSchemaStore,
    ws_url: str,
    seat: str,
) -> None:
    """Connect to a running Web CNI-MU backend WebSocket and record patched frames.

    Args:
        recorder: Active ``DefaultsRecorder`` instance.
        schema: Loaded page schema store for mapping ``page_id -> page_name``.
        ws_url: WebSocket endpoint URL (e.g. ``ws://127.0.0.1:8130/ws``).
        seat: Seat name to subscribe to (``"pilot"``, ``"copilot"``, or ``"aug"``).
    """
    import websockets

    page_name_by_id: dict[int, str] = {page.page_id: page.page_name for page in schema.pages}
    print(f"Connected mode: WebSocket ({ws_url}, seat={seat}). Press Ctrl+C to stop.")
    async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
        await ws.send(json.dumps({"type": "select_seat", "seat": seat}))
        async for raw_msg in ws:
            try:
                msg = json.loads(raw_msg)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict) or msg.get("type") != "state":
                continue
            if not msg.get("connected"):
                continue
            page_id = msg.get("page_id")
            if isinstance(page_id, str) and page_id:
                page_name = page_id
            elif isinstance(page_id, int):
                page_name = page_name_by_id.get(page_id)
            else:
                page_name = None
            recorder.record_frame(
                page_name=page_name,
                export_mode=str(msg.get("export_mode", "vanilla")),
                toggle_groups=list(msg.get("toggle_groups") or []),
            )


class _RecorderUdpProtocol(asyncio.DatagramProtocol):
    """Asyncio UDP listener that parses raw DCS datagrams for direct recording."""

    def __init__(
        self,
        recorder: DefaultsRecorder,
        schema: PageSchemaStore,
        tracker: HighlightTracker,
    ) -> None:
        """Bind recorder components to the datagram protocol.

        Args:
            recorder: Active ``DefaultsRecorder`` instance.
            schema: Loaded page schema store.
            tracker: Highlight tracker configured with no recorded defaults.
        """
        self._recorder = recorder
        self._schema = schema
        self._tracker = tracker

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        """Parse one DCS UDP JSON packet and feed proven groups to the recorder."""
        del addr
        try:
            pkt = json.loads(data.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return
        if not isinstance(pkt, dict):
            return
        seat = str(pkt.get("seat", "pilot"))
        if seat not in VALID_SEATS:
            return
        raw_text = str(pkt.get("raw", ""))
        raw_elements = parse_list_indication(raw_text)
        if not raw_elements:
            return
        export_mode = "patched" if is_patched_frame(raw_elements) else "vanilla"
        match = self._schema.match_page(raw_elements)
        page: CompiledPage | None = match.page
        _, toggle_groups = self._tracker.resolve_frame(
            seat,
            match,
            radios=pkt.get("radios") if isinstance(pkt.get("radios"), dict) else {},
            params=pkt.get("params") if isinstance(pkt.get("params"), dict) else {},
        )
        self._recorder.record_frame(
            page_name=page.page_name if page is not None else None,
            export_mode=export_mode,
            toggle_groups=toggle_groups,
        )


async def _run_udp_mode(recorder: DefaultsRecorder, schema: PageSchemaStore, host: str, port: int) -> None:
    """Listen directly on the DCS outbound UDP port and record patched frames.

    Args:
        recorder: Active ``DefaultsRecorder`` instance.
        schema: Loaded page schema store.
        host: Local bind host (from ``config.ini``).
        port: Local bind UDP port (from ``config.ini``).
    """
    loop = asyncio.get_running_loop()
    tracker = HighlightTracker(vanilla_defaults_path=Path("__nonexistent_recorder_defaults__.json"))
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _RecorderUdpProtocol(recorder, schema, tracker),
        local_addr=(host, port),
    )
    print(f"Connected mode: Direct UDP ({host}:{port}, all seats). Press Ctrl+C to stop.")
    try:
        while True:
            await asyncio.sleep(1.0)
    finally:
        transport.close()


async def _async_main(args: argparse.Namespace) -> None:
    """Dispatch CLI mode selection and manage graceful recording shutdown.

    Args:
        args: Parsed command-line arguments.
    """
    settings = load_runtime_settings()
    schema = PageSchemaStore(SCHEMA_PATH)
    recorder = DefaultsRecorder(
        output_path=args.output,
        schema=schema,
        overwrite=bool(args.overwrite),
        debug=bool(args.debug),
    )

    if args.status:
        print(recorder.format_status())
        return

    print(recorder.format_status(max_missing=10))
    print("-" * 60)
    ws_url = args.ws_url or f"ws://127.0.0.1:{settings.http_port}/ws"

    try:
        if args.mode == "ws":
            await _run_ws_mode(recorder, schema, ws_url, args.seat)
        elif args.mode == "udp":
            await _run_udp_mode(recorder, schema, settings.dcs_recv_host, settings.dcs_recv_port)
        else:
            try:
                await _run_ws_mode(recorder, schema, ws_url, args.seat)
            except (OSError, ConnectionRefusedError):
                print(f"No server reachable at {ws_url}; falling back to direct UDP listener.")
                await _run_udp_mode(recorder, schema, settings.dcs_recv_host, settings.dcs_recv_port)
    except asyncio.CancelledError:
        pass
    finally:
        print("\n" + "-" * 60)
        print(recorder.format_status())


def main() -> None:
    """Parse CLI arguments and run the Hot Start defaults recorder."""
    parser = argparse.ArgumentParser(
        description="Record ground-truth C-130J CNI-MU Hot Start toggle defaults from patched DCS."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=VANILLA_DEFAULTS_PATH,
        help=f"Output JSON file path (default: {VANILLA_DEFAULTS_PATH})",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "ws", "udp"),
        default="auto",
        help="Input source: 'ws' (running server), 'udp' (direct from DCS), or 'auto' (default).",
    )
    parser.add_argument(
        "--ws-url",
        type=str,
        default=None,
        help="Override WebSocket URL (default: ws://127.0.0.1:<http_port>/ws).",
    )
    parser.add_argument(
        "--seat",
        choices=VALID_SEATS,
        default="pilot",
        help="Seat to subscribe to in WebSocket mode (default: pilot).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite already-recorded entries instead of preserving first-seen Hot Start states.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Print compact per-page toggle group diagnostics when switching pages.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Show current coverage summary and exit without listening.",
    )
    args = parser.parse_args()

    try:
        asyncio.run(_async_main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
