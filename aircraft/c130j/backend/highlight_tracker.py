"""Highlight state resolver for C-130J CNI-MU toggle groups.

Because DCS assigns random UUIDs to most CNI-MU elements at cockpit load and
``list_indication()`` omits font size and inverted-video flags, identical-text
toggles (like ``SLAVE / MASTER`` or ``OFF / ON``) cannot always be proven from
a single frame.

Strategy:
1. **Concrete proof** (highest priority, locked & no ``?`` indicator):
   - Patched GUID style/state metadata when the optional DCS patch is active.
   - Distinct ON/OFF literal spellings (e.g. ``"ADF"`` vs ``"ADF/ "``).
   - Screen-context evidence (shared-controller static witnesses, ``ADF``
     ``EMGH``/``EMGL`` banners, and ``POWER_UP`` ``FOM`` line for ``GPS``).
   - Reordered active cells on tables (e.g. ``TOLD_LANDING_1`` flaps row).
   - External DCS radio power (``is_on``) and ``list_cockpit_params()`` checks.
   - Binary complementary deduction derived *only* from concretely proven states.
   - 3+ option rotary elimination (options whose GUID stays fixed are ``off``).
2. **Best-guess fallback** (for all non-deterministic displays):
   - Picks a sensible aircraft-default active option (e.g. ``OFF``, ``STBY``,
     ``SAFE``, ``SLAVE``, ``GPS``, ``A``) right away instead of leaving toggles
     blank.
   - Tracks GUID swaps to automatically flip the guess when the pilot clicks.
   - Always displays a non-layout-shifting ``?`` marker and always allows the
     user to tap the text directly to correct the guess (even after prior taps,
     since humans can make mistakes).
   - User taps NEVER mark a toggle as proven; if DCS/elimination later proves
     the real state, it automatically upgrades to proven and locks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
from typing import Any

from backend.config import resolve_aircraft_data_file
from backend.protocol import format_display_text
from aircraft.c130j.backend.protocol import parse_patched_guid
from aircraft.c130j.backend.schema import AlignedItem, CompiledPage, PageMatchResult

logger = logging.getLogger(__name__)


def load_vanilla_defaults(path: Path | None) -> dict[tuple[str, str], int]:
    """Load recorded Hot Start initial toggle defaults from JSON.

    Args:
        path: Path to ``data/vanilla_defaults.json``, or ``None`` to skip loading.

    Returns:
        Dictionary mapping ``(page_name, group_id)`` to the default
        ``active_option_idx`` (``-1`` for an inactive ``pair`` toggle).
    """
    if path is None or not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Failed to load vanilla defaults from %s: %s", path, exc)
        return {}

    if not isinstance(raw, dict):
        return {}
    pages = raw.get("pages")
    if not isinstance(pages, dict):
        return {}

    result: dict[tuple[str, str], int] = {}
    for page_name, groups in pages.items():
        if not isinstance(groups, dict):
            continue
        for group_id, entry in groups.items():
            if isinstance(entry, bool):
                continue
            if isinstance(entry, int):
                result[(str(page_name), str(group_id))] = entry
            elif isinstance(entry, dict):
                idx = entry.get("active_option_idx")
                if isinstance(idx, int) and not isinstance(idx, bool):
                    result[(str(page_name), str(group_id))] = idx
    return result

# Ordered preference list for guessing the default active option in a toggle group.
DEFAULT_LABEL_PRIORITY: tuple[str, ...] = (
    "OFF",
    "STBY",
    "SAFE",
    "OUT",
    "SLAVE",
    "EGI1",
    "EGI2",
    "GPS",
    "AUTO",
    "NRM",
    "PRI",
    "ROUTE 1",
    "0",
    "GND",
    "AM",
    "TR-REC",
    "MN",
    "A",
)


@dataclass
class TwoStateRecord:
    """Remembers one *proven* GUID signature for a 2-option toggle."""

    active_option_idx: int
    signature: tuple[str, ...]
    source: str


@dataclass
class GuessRecord:
    """Remembers the current best-guess (or user-tapped) state of an unproven group."""

    active_option_idx: int
    signature: tuple[str, ...]
    source: str  # "default_guess" | "user"


@dataclass
class SeatHighlightState:
    """Per-seat runtime cache separating concretely proven state from guesses."""

    # Map (page_name, guid) -> ("on" | "off", source). ONLY populated by concrete proof.
    proven_guid_states: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    # Map (page_name, group_id) -> proven TwoStateRecord for binary toggles.
    proven_two_state: dict[tuple[str, str], TwoStateRecord] = field(default_factory=dict)
    # Map (page_name, group_id) -> GuessRecord for non-deterministic toggles.
    guessed_groups: dict[tuple[str, str], GuessRecord] = field(default_factory=dict)
    # Map (page_name, anchor_seq) -> static element GUID (detects cockpit page rebuilds).
    static_anchors: dict[tuple[str, int], str] = field(default_factory=dict)
    # Map (page_name, group_id) -> previous frame's option GUID tuple (for rotary elimination).
    last_rotary_guids: dict[tuple[str, str], tuple[str, ...]] = field(default_factory=dict)

    def clear_page(self, page_name: str) -> None:
        """Drop all learned and guessed state for a page when DCS rebuilds its GUIDs.

        Args:
            page_name: Schema page identifier to invalidate.
        """
        self.proven_guid_states = {k: v for k, v in self.proven_guid_states.items() if k[0] != page_name}
        self.proven_two_state = {k: v for k, v in self.proven_two_state.items() if k[0] != page_name}
        self.guessed_groups = {k: v for k, v in self.guessed_groups.items() if k[0] != page_name}
        self.static_anchors = {k: v for k, v in self.static_anchors.items() if k[0] != page_name}
        self.last_rotary_guids = {k: v for k, v in self.last_rotary_guids.items() if k[0] != page_name}

    def clear_guesses(self, page_name: str, group_id: str | None = None) -> None:
        """Clear manual/default guesses without wiping concretely proven state.

        Args:
            page_name: Schema page identifier.
            group_id: Specific toggle group ID, or ``None`` to clear all guesses on the page.
        """
        if group_id is None:
            self.guessed_groups = {k: v for k, v in self.guessed_groups.items() if k[0] != page_name}
            return
        self.guessed_groups.pop((page_name, group_id), None)


def _values_match(actual: Any, expected: Any) -> bool:
    """Compare a live DCS cockpit param value against a schema rule target.

    Args:
        actual: Value reported by ``list_cockpit_params()``.
        expected: Target value declared in ``cni_pages.json``.

    Returns:
        True when both values match (tolerating string/numeric representations).
    """
    if actual is None:
        return False
    if str(actual).strip() == str(expected).strip():
        return True
    try:
        return abs(float(actual) - float(expected)) < 1e-3
    except (TypeError, ValueError):
        return False


def _is_toggle_ambiguous(page: CompiledPage, group: dict[str, Any]) -> bool:
    """Determine whether a toggle group has identical text in ON and OFF states.

    Groups whose options spell differently (or only exist in one state) are
    resolved automatically without needing a guess or ``?`` indicator.

    Args:
        page: Compiled page schema.
        group: Toggle group summary dict from ``page.toggle_groups``.

    Returns:
        True when runtime text alone cannot distinguish active vs. inactive states.
    """
    kind = group.get("kind")
    if kind in ("multi", "cni_toggle"):
        return True

    on_texts: set[str] = set()
    off_texts: set[str] = set()
    for opt in group.get("options", []):
        for seq in opt["seqs"]["on"]:
            if seq < len(page.elements):
                val = page.elements[seq].value
                on_texts.add(val if val is not None else "__DYNAMIC__")
        for seq in opt["seqs"]["off"]:
            if seq < len(page.elements):
                val = page.elements[seq].value
                off_texts.add(val if val is not None else "__DYNAMIC__")
    return bool(on_texts and off_texts and on_texts == off_texts)


def _pick_default_option(
    page: CompiledPage,
    group: dict[str, Any],
    ordered_opts: list[tuple[int, str]],
    exclude_idxs: set[int] | None = None,
    recorded_default: int | None = None,
) -> int:
    """Pick the best-guess default active option index for an unproven toggle.

    Prefers a ground-truth Hot Start default recorded in
    ``data/vanilla_defaults.json`` when present and valid for the currently
    visible options; otherwise falls back to ``DEFAULT_LABEL_PRIORITY`` or the
    schema's non-inverted default.

    Args:
        page: Compiled page schema.
        group: Toggle group summary dict from ``page.toggle_groups``.
        ordered_opts: Sorted list of ``(option_idx, guid)`` pairs currently visible.
        exclude_idxs: Option indices already proven ``off`` that should not be guessed.
        recorded_default: Optional ``active_option_idx`` loaded from ``vanilla_defaults.json``.

    Returns:
        Default ``option_idx`` (or ``-1`` for a single-element ``pair`` defaulted to off).
    """
    kind = group.get("kind")
    if kind == "pair":
        if recorded_default in (-1, 0):
            return recorded_default
        on_seqs = group["options"][0]["seqs"]["on"] if group.get("options") else []
        defaults_inverted = any(
            page.elements[s].invert for s in on_seqs if s < len(page.elements)
        )
        return -1 if defaults_inverted else 0

    excluded = exclude_idxs or set()
    present_ids = {idx for idx, _ in ordered_opts if idx not in excluded}
    if not present_ids:
        present_ids = {idx for idx, _ in ordered_opts}

    if recorded_default is not None and recorded_default in present_ids:
        return recorded_default

    label_to_idx: dict[str, int] = {}
    for opt in group.get("options", []):
        idx = int(opt["option_idx"])
        if idx in present_ids:
            label_to_idx[str(opt.get("label", "")).strip().upper()] = idx

    for preferred in DEFAULT_LABEL_PRIORITY:
        if preferred in label_to_idx:
            return label_to_idx[preferred]

    return min(present_ids)


def _pick_variant_element(
    page: CompiledPage,
    seqs: list[int],
    prefer_ctrl_suffix: str | None = None,
) -> Any | None:
    """Pick the best schema element for an option's ON/OFF variant list.

    Pages like ``NAV_CTRL_1`` and ``NAV_CTRL_2`` keep separate ``_p`` and
    ``_cp`` elements with opposite font sizes in the same toggle option.

    Args:
        page: Compiled page schema.
        seqs: Candidate element sequence indices for one variant role.
        prefer_ctrl_suffix: Optional controller suffix (e.g. ``"_p"`` or ``"_cp"``).

    Returns:
        Matching ``CompiledElement``, or ``None`` if ``seqs`` has no valid indices.
    """
    candidates = [page.elements[s] for s in seqs if s < len(page.elements)]
    if not candidates:
        return None
    if prefer_ctrl_suffix:
        for el in candidates:
            if any(c.endswith(prefer_ctrl_suffix) for c in el.controllers):
                return el
    return candidates[0]


def _get_variant_style(
    page: CompiledPage,
    group: dict[str, Any],
    opt_idx: int,
    is_on: bool,
    prefer_ctrl_suffix: str | None = None,
    patched_font: str | None = None,
) -> tuple[str, bool]:
    """Return the ``(font, invert)`` style for an option's ON/OFF variant.

    For inverted-box toggles (e.g. ``GPS/LAST/REF``, ``A/B/C/D``, ``OFF/ON``),
    the real C-130J display keeps the font size constant and toggles only the
    inverse-video highlight box. For non-inverted size-only toggles (e.g.
    ``POWER_UP`` NAV DB lines, ``MSTR AV ON``, ``AUTONAV``), the schema's
    ``large`` / ``small`` / ``small0`` font sizes are preserved.

    Args:
        page: Compiled page schema.
        group: Toggle group summary dict.
        opt_idx: Option index within the group.
        is_on: True to fetch the ``on`` variant style, False for the ``off`` variant.
        prefer_ctrl_suffix: Optional controller suffix (``"_p"`` or ``"_cp"``) for
            pages whose font size depends on the active INAV side.
        patched_font: Optional live font size decoded from a patched DCS GUID.

    Returns:
        Tuple ``(font, invert)`` where ``font`` is ``"large"``, ``"small"``, or ``"small0"``.
    """
    for opt in group.get("options", []):
        if int(opt["option_idx"]) != opt_idx:
            continue
        on_seqs = opt.get("seqs", {}).get("on", [])
        off_seqs = opt.get("seqs", {}).get("off", [])
        on_el = _pick_variant_element(page, on_seqs, prefer_ctrl_suffix)
        off_el = _pick_variant_element(page, off_seqs, prefer_ctrl_suffix)

        if on_el is not None and on_el.invert:
            # Inverted toggle: keep font size constant (preferring live patched font,
            # while preserving schema "small0" when the 1-bit patched flag is "small").
            font = (
                "small0"
                if on_el.font == "small0" and patched_font == "small"
                else (patched_font if patched_font is not None else on_el.font)
            )
            return font, is_on

        target = on_el if is_on else off_el
        if target is not None:
            font = (
                "small0"
                if target.font == "small0" and patched_font == "small"
                else (patched_font if patched_font is not None else target.font)
            )
            return font, target.invert
    return (patched_font if patched_font is not None else "large", True) if is_on else (
        patched_font if patched_font is not None else "large",
        False,
    )


def _check_spelling_proof(
    page: CompiledPage,
    group: dict[str, Any],
    opts_live: dict[int, AlignedItem],
) -> tuple[int | None, set[int]]:
    """Detect active/inactive options from distinct ON vs OFF literal spellings.

    Handles cases like ``UHF1``/``UHF2`` option 0 where active text is ``"ADF"``
    and inactive text is ``"ADF/ "``.

    Args:
        page: Compiled page schema.
        group: Toggle group summary dict.
        opts_live: Map of ``option_idx -> AlignedItem`` for the current frame.

    Returns:
        Tuple ``(proven_on_idx, proven_off_idxs)``.
    """
    proven_on: int | None = None
    proven_off: set[int] = set()
    for opt in group.get("options", []):
        idx = int(opt["option_idx"])
        it = opts_live.get(idx)
        if it is None:
            continue
        on_vals = {
            page.elements[s].value
            for s in opt.get("seqs", {}).get("on", [])
            if s < len(page.elements) and page.elements[s].value is not None
        }
        off_vals = {
            page.elements[s].value
            for s in opt.get("seqs", {}).get("off", [])
            if s < len(page.elements) and page.elements[s].value is not None
        }
        if not on_vals or not off_vals or on_vals == off_vals:
            continue
        if it.raw.text in on_vals and it.raw.text not in off_vals:
            proven_on = idx
        elif it.raw.text in off_vals and it.raw.text not in on_vals:
            proven_off.add(idx)
    return proven_on, proven_off


def _resolve_from_page_context(
    page: CompiledPage,
    group: dict[str, Any],
    opts_live: dict[int, AlignedItem],
    aligned: list[AlignedItem],
    radios: dict[str, dict[str, Any]],
) -> tuple[int | None, str | None]:
    """Prove a toggle group's active option from deterministic on-screen evidence.

    Checks three zero-guesswork rules derived directly from the C-130J Lua pages:
    - **Rule A (shared-controller static witnesses):** non-toggle static elements
      gated on the exact same controller as one option (e.g. ``UHF1``/``UHF2``
      ``"GUARD"`` banner or ``CARP_INIT_6`` ``" HARP"``/``" DRIVE DIST"`` labels).
    - **Rule B (ADF emergency mode):** ``EMGH``/``EMGL`` banners prove ``HI``/``LO``;
      absence proves ``OFF`` only when the ADF radio itself is proven powered on.
    - **Rule C (POWER_UP alignment):** visible ``FOM ...`` readout proves ``GPS``.

    Args:
        page: Compiled schema for the active CNI-MU page.
        group: Toggle group summary dict from ``page.toggle_groups``.
        opts_live: Map of ``option_idx -> AlignedItem`` for the current frame.
        aligned: All aligned elements for the current frame.
        radios: Radio state dict from ``dcs_glasspad_export.lua``.

    Returns:
        Tuple ``(active_option_idx, source)`` when concretely proven, else
        ``(None, None)``.
    """
    options = group.get("options", [])
    if not options:
        return None, None

    label_to_idx = {
        str(opt.get("label", "")).strip().upper(): int(opt["option_idx"])
        for opt in options
        if int(opt["option_idx"]) in opts_live
    }

    # Rule A: Generic shared-controller static witness proof.
    ctrl_to_opts: dict[str, set[int]] = {}
    for opt in options:
        opt_idx = int(opt["option_idx"])
        for ctrl in opt.get("ctrls", {}).get("on", []):
            ctrl_to_opts.setdefault(ctrl, set()).add(opt_idx)

    unique_ctrl_to_opt = {
        ctrl: next(iter(idxs))
        for ctrl, idxs in ctrl_to_opts.items()
        if len(idxs) == 1
    }
    if unique_ctrl_to_opt:
        witness_seqs_by_opt: dict[int, set[int]] = {}
        for el in page.elements:
            if el.toggle_group is not None or not el.is_static:
                continue
            if len(el.controllers) != 1:
                continue
            opt_idx = unique_ctrl_to_opt.get(el.controllers[0])
            if opt_idx is not None:
                witness_seqs_by_opt.setdefault(opt_idx, set()).add(el.seq)

        if witness_seqs_by_opt:
            present_seqs = {
                item.schema_el.seq
                for item in aligned
                if item.schema_el is not None and item.raw.text.strip()
            }
            matched_opts = [
                opt_idx
                for opt_idx, seqs in witness_seqs_by_opt.items()
                if opt_idx in opts_live and (seqs & present_seqs)
            ]
            if len(matched_opts) == 1:
                return matched_opts[0], "screen_context"
            if (
                not matched_opts
                and len(options) == 2
                and len(opts_live) == 2
                and len(witness_seqs_by_opt) == 1
            ):
                witnessed_idx = next(iter(witness_seqs_by_opt))
                other_idxs = [idx for idx in opts_live if idx != witnessed_idx]
                if len(other_idxs) == 1:
                    return other_idxs[0], "screen_context"

    # Rule B: ADF1 / ADF2 EMG (HI / LO / OFF) from the emg_act banner.
    gid = str(group.get("group_id", ""))
    if page.page_name in ("ADF1", "ADF2") and gid.startswith(("multi_adf1_emg_", "multi_adf2_emg_")):
        prefix = page.page_name.lower()
        emg_ctrl = f"{prefix}_emg_act"
        saw_emg = False
        for item in aligned:
            sch = item.schema_el
            if sch is None or emg_ctrl not in sch.controllers:
                continue
            txt = item.raw.text.strip().upper()
            if not txt:
                continue
            saw_emg = True
            if txt == "EMGH" and "HI" in label_to_idx:
                return label_to_idx["HI"], "screen_context"
            if txt == "EMGL" and "LO" in label_to_idx:
                return label_to_idx["LO"], "screen_context"
        if not saw_emg and radios.get(prefix, {}).get("on") is True and "OFF" in label_to_idx:
            return label_to_idx["OFF"], "screen_context"

    # Rule C: POWER_UP ALIGN POS (GPS / LAST / REF) — visible FOM readout proves GPS.
    if page.page_name == "POWER_UP" and gid.startswith("multi_power_up_align_"):
        for item in aligned:
            sch = item.schema_el
            if sch is None or "power_up_fom" not in sch.controllers:
                continue
            if item.raw.text.strip().upper().startswith("FOM") and "GPS" in label_to_idx:
                return label_to_idx["GPS"], "screen_context"

    # Rule D: WT_BAL_IDX ARM / MOM — top-right column header prints "WT/ARM" or "WT/MOM".
    if page.page_name == "WT_BAL_IDX" and "ARM" in label_to_idx and "MOM" in label_to_idx:
        for item in aligned:
            sch = item.schema_el
            if sch is None or "wt_arm_or_mom" not in sch.controllers:
                continue
            txt = item.raw.text.strip().upper()
            if "WT/ARM" in txt:
                return label_to_idx["ARM"], "screen_context"
            if "WT/MOM" in txt:
                return label_to_idx["MOM"], "screen_context"

    return None, None


def _resolve_from_patched(
    page: CompiledPage,
    group: dict[str, Any],
    opts_live: dict[int, AlignedItem],
    prefer_ctrl_suffix: str | None = None,
) -> tuple[bool, set[int]]:
    """Resolve a toggle group's active option(s) directly from patched GUID metadata.

    Handles inverted-box toggles, normal size-only toggles (e.g. ``POWER_UP``
    ``NAV DB``), inverted-convention size-only toggles (e.g. ``MSTR AV ON``
    and ``AUTONAV``, where ``small`` represents the active ``_on`` state), and
    groups where multiple options are highlighted at once (e.g. ``LEG_DETAIL_2``
    ``WP TRANS`` showing both ``DEF`` and the inherited route default ``CP``).

    Args:
        page: Compiled page schema.
        group: Toggle group summary dict from ``page.toggle_groups``.
        opts_live: Map of ``option_idx -> AlignedItem`` for the current frame.
        prefer_ctrl_suffix: Optional controller suffix (``"_p"`` or ``"_cp"``).

    Returns:
        Tuple ``(proven, active_option_idxs)``. ``proven`` is False when no live
        option in the group carries patched GUID metadata (vanilla mode) or an
        element cannot be classified.
    """
    patched_items = {idx: it for idx, it in opts_live.items() if it.raw.patched is not None}
    if not patched_items:
        return False, set()

    kind = group.get("kind")
    opt_by_idx = {int(opt["option_idx"]): opt for opt in group.get("options", [])}
    active_flags: dict[int, bool] = {}

    for opt_idx, it in patched_items.items():
        p = it.raw.patched
        assert p is not None
        opt_def = opt_by_idx.get(opt_idx)
        on_el = None
        off_el = None
        if opt_def is not None:
            on_seqs = opt_def.get("seqs", {}).get("on", [])
            off_seqs = opt_def.get("seqs", {}).get("off", [])
            on_el = _pick_variant_element(page, on_seqs, prefer_ctrl_suffix)
            off_el = _pick_variant_element(page, off_seqs, prefer_ctrl_suffix)

        if on_el is not None and off_el is not None and on_el.invert != off_el.invert:
            is_on = p.invert == on_el.invert
        elif on_el is not None and off_el is not None and (on_el.font == "large") != (off_el.font == "large"):
            is_on = (p.font == "large") == (on_el.font == "large")
        elif p.toggle_on:
            is_on = True
        elif it.schema_el is not None and it.schema_el.toggle_group is not None:
            is_on = it.schema_el.toggle_group.get("role") == "on"
        else:
            return False, set()

        active_flags[opt_idx] = is_on

    if kind == "pair":
        if 0 not in active_flags:
            return False, set()
        return True, ({0} if active_flags[0] else set())

    return True, {idx for idx, flag in active_flags.items() if flag}


class HighlightTracker:
    """Maintains per-seat proven and guessed highlight state across live DCS frames."""

    def __init__(self, vanilla_defaults_path: Path | None = None) -> None:
        """Initialize per-seat state buckets and load optional recorded defaults.

        Args:
            vanilla_defaults_path: Optional override path for ``vanilla_defaults.json``;
                defaults to ``aircraft/c130j/data/vanilla_defaults.json``.
        """
        self._seats: dict[str, SeatHighlightState] = {}
        defaults_path = (
            vanilla_defaults_path
            if vanilla_defaults_path is not None
            else resolve_aircraft_data_file("c130j", "vanilla_defaults.json")
        )
        self._recorded_defaults: dict[tuple[str, str], int] = load_vanilla_defaults(defaults_path)

    def _state(self, seat: str) -> SeatHighlightState:
        """Get or create the state cache for a CNI-MU seat.

        Args:
            seat: One of ``"pilot"`` or ``"copilot"``.

        Returns:
            Mutable ``SeatHighlightState`` instance.
        """
        if seat not in self._seats:
            self._seats[seat] = SeatHighlightState()
        return self._seats[seat]

    def _is_group_proven(
        self,
        st: SeatHighlightState,
        page_name: str,
        group_id: str,
        option_guids: list[str],
    ) -> bool:
        """Check whether a toggle group is already concretely proven.

        Args:
            st: Per-seat state cache.
            page_name: Active schema page name.
            group_id: Toggle group ID.
            option_guids: Live DCS GUIDs for all options currently visible in the group.

        Returns:
            True if proven by concrete DCS evidence (order, param, pixel, or elimination).
        """
        if (page_name, group_id) in st.proven_two_state:
            return True
        if len(option_guids) == 1:
            return (page_name, option_guids[0]) in st.proven_guid_states
        if option_guids and all((page_name, g) in st.proven_guid_states for g in option_guids):
            return True
        return any(
            st.proven_guid_states.get((page_name, g), (None, ""))[0] == "on"
            for g in option_guids
        )

    def apply_pixel_proof(
        self,
        seat: str,
        page_name: str,
        group_id: str,
        kind: str,
        ordered_opts: list[tuple[int, str]],
        active_idxs: set[int],
    ) -> bool:
        """Commit a concrete ``display_pixel`` proof for one toggle group.

        Never overrides patched GUID proofs. Writes every visible option's state
        into ``proven_guid_states`` so 0-, 1-, and multi-active groups lock cleanly.

        Args:
            seat: CNI-MU seat name (``"pilot"`` or ``"copilot"``).
            page_name: Active schema page name.
            group_id: Toggle group ID.
            kind: Group kind (``"pair"``, ``"multi"``, or ``"cni_toggle"``).
            ordered_opts: Sorted list of ``(option_idx, guid)`` pairs currently visible.
            active_idxs: Set of active option indices proven from exported pixels.

        Returns:
            True if any proven state changed and the seat should be re-rendered.
        """
        if not ordered_opts:
            return False
        if any(parse_patched_guid(g) is not None for _, g in ordered_opts):
            return False

        st = self._state(seat)
        # Never overwrite ground-truth patched GUID metadata.
        for _, guid in ordered_opts:
            existing = st.proven_guid_states.get((page_name, guid))
            if existing is not None and existing[1] == "patched_guid":
                return False

        changed = False
        cur_sig = tuple(g for _, g in ordered_opts)
        for opt_idx, guid in ordered_opts:
            new_state = ("on" if opt_idx in active_idxs else "off", "display_pixel")
            key = (page_name, guid)
            if st.proven_guid_states.get(key) != new_state:
                st.proven_guid_states[key] = new_state
                changed = True

        if kind != "pair" and len(ordered_opts) == 2 and len(active_idxs) == 1:
            active_only = next(iter(active_idxs))
            two_key = (page_name, group_id)
            prev_two = st.proven_two_state.get(two_key)
            if (
                prev_two is None
                or prev_two.signature != cur_sig
                or prev_two.active_option_idx != active_only
                or prev_two.source != "display_pixel"
            ):
                st.proven_two_state[two_key] = TwoStateRecord(
                    active_option_idx=active_only,
                    signature=cur_sig,
                    source="display_pixel",
                )
                changed = True

        if st.guessed_groups.pop((page_name, group_id), None) is not None:
            changed = True
        return changed

    def apply_pixel_pair_both_guids(
        self,
        seat: str,
        page_name: str,
        group_id: str,
        on_guid: str,
        off_guid: str,
    ) -> bool:
        """Commit both proven GUIDs of a single-element size-only ``pair`` toggle.

        Args:
            seat: CNI-MU seat name.
            page_name: Active schema page name.
            group_id: Toggle group ID.
            on_guid: GUID proven to correspond to the ``on`` variant.
            off_guid: GUID proven to correspond to the ``off`` variant.

        Returns:
            True if proven state changed.
        """
        if parse_patched_guid(on_guid) is not None or parse_patched_guid(off_guid) is not None:
            return False
        st = self._state(seat)
        for guid in (on_guid, off_guid):
            existing = st.proven_guid_states.get((page_name, guid))
            if existing is not None and existing[1] == "patched_guid":
                return False

        changed = False
        on_key = (page_name, on_guid)
        off_key = (page_name, off_guid)
        if st.proven_guid_states.get(on_key) != ("on", "display_pixel"):
            st.proven_guid_states[on_key] = ("on", "display_pixel")
            changed = True
        if st.proven_guid_states.get(off_key) != ("off", "display_pixel"):
            st.proven_guid_states[off_key] = ("off", "display_pixel")
            changed = True
        if st.guessed_groups.pop((page_name, group_id), None) is not None:
            changed = True
        return changed

    def apply_pixel_guess(
        self,
        seat: str,
        page_name: str,
        group_id: str,
        cur_sig: tuple[str, ...],
        active_option_idx: int,
    ) -> bool:
        """Store an initial pixel-informed guess for an unproven toggle (keeps ``?``).

        Does not overwrite concretely proven toggles or explicit user taps for
        the same GUID signature.

        Args:
            seat: CNI-MU seat name.
            page_name: Active schema page name.
            group_id: Toggle group ID.
            cur_sig: Current option GUID tuple.
            active_option_idx: Guessed active option index (``-1`` for inactive ``pair``).

        Returns:
            True if the stored guess changed.
        """
        if not cur_sig or any(parse_patched_guid(g) is not None for g in cur_sig):
            return False
        st = self._state(seat)
        if self._is_group_proven(st, page_name, group_id, list(cur_sig)):
            return False

        key = (page_name, group_id)
        prev = st.guessed_groups.get(key)
        if prev is not None and prev.signature == cur_sig:
            if prev.source == "user":
                return False
            if prev.source == "pixel_guess" and prev.active_option_idx == active_option_idx:
                return False

        st.guessed_groups[key] = GuessRecord(
            active_option_idx=active_option_idx,
            signature=cur_sig,
            source="pixel_guess",
        )
        return True

    def get_unresolved_groups(
        self,
        seat: str,
        match: PageMatchResult,
    ) -> tuple[set[str], bool]:
        """Return ambiguous toggle group IDs on ``match.page`` not yet concretely proven.

        Args:
            seat: CNI-MU seat name.
            match: Latest alignment result for the seat.

        Returns:
            Tuple ``(unresolved_group_ids, page_rebuilt)``.
        """
        if match.page is None:
            return set(), False
        page = match.page
        st = self._state(seat)
        rebuilt = self._check_static_anchors(st, page, match.aligned)

        group_guids: dict[str, list[tuple[int, str]]] = {}
        for item in match.aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                group_guids.setdefault(tg["group_id"], []).append((opt_idx, item.raw.guid))

        unresolved: set[str] = set()
        for gid, group in page.toggle_groups.items():
            entries = group_guids.get(gid)
            if not entries or not _is_toggle_ambiguous(page, group):
                continue
            guids = [g for _, g in sorted(entries)]
            if not self._is_group_proven(st, page.page_name, gid, guids):
                unresolved.add(gid)
        return unresolved, rebuilt

    def calibrate_toggle(
        self,
        seat: str,
        page_name: str,
        group_id: str,
        active_option_idx: int,
        active_guid: str,
        options: list[dict[str, Any]],
    ) -> None:
        """Update the user's guess for a non-deterministic toggle group.

        User taps NEVER mark a toggle as proven (because a user can tap the wrong
        option), so it remains marked with ``?`` and remains tappable. Taps on
        concretely proven toggles are ignored.

        Args:
            seat: CNI-MU seat name.
            page_name: Active schema page name.
            group_id: Toggle group ID from the rendered frame.
            active_option_idx: Index of the option the user tapped as active.
            active_guid: Live DCS GUID of that tapped option element.
            options: List of ``{"option_idx": int, "guid": str}`` for all options in the group.
        """
        st = self._state(seat)
        ordered = sorted((int(o["option_idx"]), str(o["guid"])) for o in options)
        sig = tuple(g for _, g in ordered)
        if not sig:
            return

        # Patched-mode toggles carry ground-truth state from DCS and cannot be overridden.
        if any(parse_patched_guid(g) is not None for g in sig):
            return

        # Concretely proven toggles are locked and cannot be overridden by user taps.
        if self._is_group_proven(st, page_name, group_id, list(sig)):
            return

        if len(ordered) == 1:
            prev = st.guessed_groups.get((page_name, group_id))
            if prev is not None and prev.signature == sig:
                next_idx = -1 if prev.active_option_idx == 0 else 0
            else:
                next_idx = 0 if active_option_idx == 0 else -1
            st.guessed_groups[(page_name, group_id)] = GuessRecord(
                active_option_idx=next_idx,
                signature=sig,
                source="user",
            )
            return

        st.guessed_groups[(page_name, group_id)] = GuessRecord(
            active_option_idx=active_option_idx,
            signature=sig,
            source="user",
        )

    def reset_calibration(
        self,
        seat: str,
        page_name: str | None = None,
        group_id: str | None = None,
        group_guids: list[str] | None = None,
    ) -> None:
        """Reset manual guesses back to aircraft defaults (preserving proven state).

        Args:
            seat: CNI-MU seat name.
            page_name: Target page name, or ``None`` to clear all guesses on the seat.
            group_id: Optional single toggle group to reset.
            group_guids: Unused; kept for WebSocket payload compatibility.
        """
        del group_guids
        st = self._state(seat)
        if page_name is None:
            st.guessed_groups.clear()
            return
        st.clear_guesses(page_name, group_id)

    def _check_static_anchors(
        self, st: SeatHighlightState, page: CompiledPage, aligned: list[AlignedItem]
    ) -> bool:
        """Invalidate a page's cached GUIDs if any fixed literal changed GUID.

        Args:
            st: Per-seat state cache.
            page: Active schema page.
            aligned: Aligned elements for the current frame.

        Returns:
            True if a page rebuild was detected and cached state was cleared.
        """
        seen_anchors: dict[int, str] = {}
        for item in aligned:
            sch = item.schema_el
            if sch is None or not sch.is_static or sch.toggle_group is not None:
                continue
            if sch.is_title or sch.is_scratchpad:
                continue
            seen_anchors[sch.seq] = item.raw.guid

        rebuilt = False
        for seq, guid in seen_anchors.items():
            prev = st.static_anchors.get((page.page_name, seq))
            if prev is not None and prev != guid:
                st.clear_page(page.page_name)
                rebuilt = True
                break

        for seq, guid in seen_anchors.items():
            st.static_anchors[(page.page_name, seq)] = guid
        return rebuilt

    def _resolve_from_external(
        self,
        group: dict[str, Any],
        options_live: dict[int, AlignedItem],
        radios: dict[str, dict[str, Any]],
        params: dict[str, Any],
    ) -> int | None:
        """Try to prove the active option index from DCS radio/param data.

        Args:
            group: Toggle group summary dict from schema.
            options_live: Map of ``option_idx -> AlignedItem`` for this frame.
            radios: Radio states sent by ``dcs_glasspad_export.lua``.
            params: Selected cockpit parameters sent by ``dcs_glasspad_export.lua``.

        Returns:
            Active ``option_idx`` if unambiguously proven, else ``None``.
        """
        ext_links = group.get("external_links", [])
        if not ext_links:
            return None

        for link in ext_links:
            if link.get("type") == "radio_power":
                radio_name = link.get("radio")
                is_on = radios.get(radio_name, {}).get("on")
                if isinstance(is_on, bool):
                    target_label = "ON" if is_on else "OFF"
                    for opt in group.get("options", []):
                        if opt["option_idx"] in options_live and opt["label"].strip().upper() == target_label:
                            return opt["option_idx"]

        for link in ext_links:
            if link.get("type") != "cockpit_param":
                continue
            param_name = link.get("param")
            if param_name not in params:
                continue
            if not _values_match(params[param_name], link.get("when")):
                continue

            ctrl = link.get("ctrl", "")
            if group.get("kind") == "cni_toggle":
                wants_on = ctrl.endswith("_on")
                wants_out = ctrl.endswith("_out")
                wants_off = ctrl.endswith("_off")
                for opt in group.get("options", []):
                    lbl = opt["label"].strip().upper()
                    if wants_on and lbl == "ON":
                        return opt["option_idx"]
                    if wants_out and lbl == "OUT":
                        return opt["option_idx"]
                    if wants_off and lbl == "OFF":
                        return opt["option_idx"]
            elif group.get("kind") == "pair":
                if ctrl.endswith("_on"):
                    return 0
                if ctrl.endswith("_off"):
                    return -1
            elif group.get("kind") == "multi":
                for opt in group.get("options", []):
                    opt_idx = opt["option_idx"]
                    if opt_idx in options_live and ctrl in opt.get("ctrls", {}).get("on", []):
                        return opt_idx

        return None

    def _apply_rotary_elimination(
        self,
        st: SeatHighlightState,
        page_name: str,
        group_id: str,
        ordered_opts: list[tuple[int, str]],
    ) -> None:
        """Prove active/inactive GUIDs across consecutive frames of 3+ option rotaries.

        When a 3+ option rotary moves, only two options swap GUIDs while the
        others hold steady. Every unchanged GUID is mathematically guaranteed
        plain (``off``). Writes strictly to ``proven_guid_states``.

        Args:
            st: Per-seat state cache.
            page_name: Active schema page name.
            group_id: Toggle group ID.
            ordered_opts: Sorted list of ``(option_idx, guid)`` pairs for the current frame.
        """
        cur_guids = tuple(g for _, g in ordered_opts)
        prev_guids = st.last_rotary_guids.get((page_name, group_id))
        st.last_rotary_guids[(page_name, group_id)] = cur_guids

        if prev_guids is None or len(prev_guids) != len(cur_guids) or prev_guids == cur_guids:
            return

        changed = [i for i in range(len(cur_guids)) if prev_guids[i] != cur_guids[i]]
        unchanged = [i for i in range(len(cur_guids)) if prev_guids[i] == cur_guids[i]]

        if unchanged:
            for i in unchanged:
                st.proven_guid_states[(page_name, cur_guids[i])] = ("off", "elimination")

        if len(changed) == 2:
            a, b = changed
            prev_a_state = st.proven_guid_states.get((page_name, prev_guids[a]))
            prev_b_state = st.proven_guid_states.get((page_name, prev_guids[b]))
            if prev_a_state and prev_a_state[0] == "off":
                st.proven_guid_states[(page_name, cur_guids[a])] = ("on", "elimination")
                st.proven_guid_states[(page_name, cur_guids[b])] = ("off", "elimination")
                st.proven_guid_states[(page_name, prev_guids[b])] = ("on", "elimination")
            elif prev_b_state and prev_b_state[0] == "off":
                st.proven_guid_states[(page_name, cur_guids[b])] = ("on", "elimination")
                st.proven_guid_states[(page_name, cur_guids[a])] = ("off", "elimination")
                st.proven_guid_states[(page_name, prev_guids[a])] = ("on", "elimination")

        unknown = [
            i for i in range(len(cur_guids)) if (page_name, cur_guids[i]) not in st.proven_guid_states
        ]
        off_count = sum(
            1
            for i in range(len(cur_guids))
            if st.proven_guid_states.get((page_name, cur_guids[i]), (None, ""))[0] == "off"
        )
        if len(unknown) == 1 and off_count == len(cur_guids) - 1:
            st.proven_guid_states[(page_name, cur_guids[unknown[0]])] = ("on", "elimination")

    def _update_and_get_guess(
        self,
        st: SeatHighlightState,
        page: CompiledPage,
        group: dict[str, Any],
        ordered_opts: list[tuple[int, str]],
        exclude_idxs: set[int] | None = None,
    ) -> GuessRecord:
        """Retrieve or create the best-guess state for a non-deterministic group.

        Automatically flips the guess whenever the live GUIDs swap in a way that
        indicates the user clicked the toggle in DCS or via an LSK button.

        Args:
            st: Per-seat state cache.
            page: Active schema page.
            group: Toggle group summary dict.
            ordered_opts: Sorted list of ``(option_idx, guid)`` pairs currently visible.
            exclude_idxs: Option indices already proven ``off`` (excluded from guesses).

        Returns:
            Current ``GuessRecord`` for rendering.
        """
        key = (page.page_name, group["group_id"])
        cur_sig = tuple(g for _, g in ordered_opts)
        excluded = exclude_idxs or set()
        rec = st.guessed_groups.get(key)

        recorded_default = self._recorded_defaults.get(key)
        if rec is None or len(rec.signature) != len(cur_sig):
            default_idx = _pick_default_option(
                page, group, ordered_opts, excluded, recorded_default=recorded_default
            )
            rec = GuessRecord(active_option_idx=default_idx, signature=cur_sig, source="default_guess")
            st.guessed_groups[key] = rec
            return rec

        if cur_sig != rec.signature:
            changed = [i for i in range(len(cur_sig)) if cur_sig[i] != rec.signature[i]]
            if len(cur_sig) == 1:
                rec.active_option_idx = -1 if rec.active_option_idx == 0 else 0
            elif len(cur_sig) == 2 and len(changed) == 2:
                idx_a, idx_b = ordered_opts[0][0], ordered_opts[1][0]
                rec.active_option_idx = idx_b if rec.active_option_idx == idx_a else idx_a
            elif len(cur_sig) >= 3 and len(changed) == 2:
                a, b = changed
                idx_a, idx_b = ordered_opts[a][0], ordered_opts[b][0]
                if rec.active_option_idx == idx_a:
                    rec.active_option_idx = idx_b
                elif rec.active_option_idx == idx_b:
                    rec.active_option_idx = idx_a
            rec.signature = cur_sig

        # Avoid guessing an option that DCS has already proven OFF (e.g. "ADF/ ").
        if rec.active_option_idx in excluded and len(ordered_opts) > len(excluded):
            rec.active_option_idx = _pick_default_option(
                page, group, ordered_opts, excluded, recorded_default=recorded_default
            )

        return rec

    def resolve_frame(
        self,
        seat: str,
        match: PageMatchResult,
        radios: dict[str, dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Produce browser-ready display elements and toggle-group states for one frame.

        Args:
            seat: CNI-MU seat name (``pilot`` or ``copilot``).
            match: Page alignment result from ``PageSchemaStore.match_page``.
            radios: Optional radio device state dict from DCS.
            params: Optional filtered cockpit parameters dict from DCS.

        Returns:
            Tuple ``(elements, toggle_groups)`` ready for JSON serialization over WebSocket.
        """
        radios = radios or {}
        params = params or {}
        st = self._state(seat)

        if match.page is None:
            fallback_els: list[dict[str, Any]] = []
            non_empty = [item.raw for item in match.aligned if item.raw.text.strip()]
            total = max(len(non_empty), 1)
            for idx, raw in enumerate(non_empty):
                y = 0.06 + (idx / max(total - 1, 1)) * 0.86 if total > 1 else 0.08
                is_title = raw.guid == "cni_title"
                fallback_els.append(
                    {
                        "guid": raw.guid,
                        "text": format_display_text(raw.text),
                        "x": 0.5 if is_title else 0.04,
                        "y": round(0.055 if is_title else y, 4),
                        "align": "Center" if is_title else "Left",
                        "font": raw.patched.font if raw.patched is not None else "large",
                        "invert": raw.patched.invert if raw.patched is not None else False,
                        "group_id": None,
                        "option_idx": None,
                        "toggle_state": None,
                        "show_q": False,
                        "q_side": None,
                        "user_tapped": False,
                    }
                )
            return fallback_els, []

        page = match.page
        self._check_static_anchors(st, page, match.aligned)

        # On NAV_CTRL_1 / NAV_CTRL_2, INAV1 uses "_p" font sizes while INAV2 uses "_cp".
        prefer_ctrl_suffix: str | None = None
        if page.page_name in ("NAV_CTRL_1", "NAV_CTRL_2"):
            title_txt = next(
                (it.raw.text.upper() for it in match.aligned if it.raw.guid == "cni_title"),
                "",
            )
            if "INAV2" in title_txt:
                prefer_ctrl_suffix = "_cp"
            elif "INAV1" in title_txt:
                prefer_ctrl_suffix = "_p"
            elif seat == "copilot":
                prefer_ctrl_suffix = "_cp"
            else:
                prefer_ctrl_suffix = "_p"

        group_items: dict[str, dict[int, AlignedItem]] = {}
        for item in match.aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                group_items.setdefault(tg["group_id"], {})[opt_idx] = item

        resolved_groups: dict[str, dict[str, Any]] = {}
        # Map raw.index -> (font, invert, toggle_state, show_q, q_side, user_tapped)
        element_override: dict[int, tuple[str, bool, str, bool, str | None, bool]] = {}

        for gid, group in page.toggle_groups.items():
            opts_live = group_items.get(gid, {})
            if not opts_live:
                continue

            kind = group.get("kind")
            ambiguous = _is_toggle_ambiguous(page, group)
            ordered_opts = sorted((idx, it.raw.guid) for idx, it in opts_live.items())
            cur_sig = tuple(g for _, g in ordered_opts)
            source: str | None = None
            proven = False
            active_idx: int | None = None
            active_idxs: set[int] | None = None

            # Tier -1: Ground-truth style/state embedded in patched DCS GUIDs.
            patched_proven, patched_active_set = _resolve_from_patched(
                page, group, opts_live, prefer_ctrl_suffix=prefer_ctrl_suffix
            )
            if patched_proven:
                proven = True
                source = "patched_guid"
                active_idxs = patched_active_set
                if kind == "pair":
                    active_idx = 0 if 0 in patched_active_set else -1
                    it = opts_live.get(0)
                    if it is not None:
                        st.proven_guid_states[(page.page_name, it.raw.guid)] = (
                            ("on" if 0 in patched_active_set else "off"),
                            source,
                        )
                else:
                    active_idx = next(iter(patched_active_set)) if len(patched_active_set) == 1 else None
                    for opt_idx, guid in ordered_opts:
                        st.proven_guid_states[(page.page_name, guid)] = (
                            ("on" if opt_idx in patched_active_set else "off"),
                            source,
                        )
                    if len(ordered_opts) == 2 and len(patched_active_set) == 1:
                        st.proven_two_state[(page.page_name, gid)] = TwoStateRecord(
                            active_option_idx=active_idx, signature=cur_sig, source=source
                        )

            # Always feed 3+ option rotaries into elimination so they can upgrade to proven.
            if not proven and kind == "multi" and len(ordered_opts) >= 3:
                self._apply_rotary_elimination(st, page.page_name, gid, ordered_opts)

            # Tier 0: Distinct ON vs OFF literal spellings (e.g. "ADF" vs "ADF/ ").
            if not proven:
                spell_on, spell_off = _check_spelling_proof(page, group, opts_live)
                for off_idx in spell_off:
                    if off_idx in opts_live:
                        st.proven_guid_states[(page.page_name, opts_live[off_idx].raw.guid)] = ("off", "spelling")
                if spell_on is not None and kind == "multi":
                    active_idx = spell_on
                    proven = True
                    source = "spelling"
                    for opt_idx, guid in ordered_opts:
                        st.proven_guid_states[(page.page_name, guid)] = (
                            ("on" if opt_idx == spell_on else "off"),
                            source,
                        )

            # Tier 0b: Deterministic on-screen context evidence (witness labels, EMGH/EMGL, FOM).
            if not proven:
                ctx_active, ctx_source = _resolve_from_page_context(
                    page, group, opts_live, match.aligned, radios
                )
                if ctx_active is not None:
                    proven = True
                    source = ctx_source or "screen_context"
                    if kind == "pair":
                        it = opts_live.get(0)
                        if it is not None:
                            st.proven_guid_states[(page.page_name, it.raw.guid)] = (
                                ("on" if ctx_active == 0 else "off"),
                                source,
                            )
                        active_idx = 0 if ctx_active == 0 else -1
                    else:
                        active_idx = ctx_active
                        for opt_idx, guid in ordered_opts:
                            st.proven_guid_states[(page.page_name, guid)] = (
                                ("on" if opt_idx == ctx_active else "off"),
                                source,
                            )
                        if len(ordered_opts) == 2:
                            st.proven_two_state[(page.page_name, gid)] = TwoStateRecord(
                                active_option_idx=ctx_active, signature=cur_sig, source=source
                            )

            # Tier 1: Reordered table active cell (e.g. TOLD_LANDING_1 flaps).
            if not proven and any(it.match_kind == "reordered_on" for it in opts_live.values()):
                for opt_idx, it in opts_live.items():
                    if it.match_kind == "reordered_on":
                        st.proven_guid_states[(page.page_name, it.raw.guid)] = ("on", "order")
                        active_idx = opt_idx
                        proven = True
                        source = "order"

            # Tier 2: External DCS radio/cockpit param cross-check.
            if not proven:
                ext_active = self._resolve_from_external(group, opts_live, radios, params)
                if ext_active is not None:
                    proven = True
                    source = "dcs_param"
                    if kind == "pair":
                        it = opts_live.get(0)
                        if it:
                            st.proven_guid_states[(page.page_name, it.raw.guid)] = (
                                ("on" if ext_active == 0 else "off"),
                                source,
                            )
                            active_idx = 0 if ext_active == 0 else -1
                    else:
                        active_idx = ext_active
                        for opt_idx, guid in ordered_opts:
                            st.proven_guid_states[(page.page_name, guid)] = (
                                ("on" if opt_idx == ext_active else "off"),
                                source,
                            )
                        if len(ordered_opts) == 2:
                            st.proven_two_state[(page.page_name, gid)] = TwoStateRecord(
                                active_option_idx=ext_active, signature=cur_sig, source=source
                            )

            # Tier 3: Complementary deduction from a previously *proven* binary record.
            if not proven and len(ordered_opts) == 2 and (page.page_name, gid) in st.proven_two_state:
                rec = st.proven_two_state[(page.page_name, gid)]
                idx_a, idx_b = ordered_opts[0][0], ordered_opts[1][0]
                if cur_sig == rec.signature:
                    active_idx = rec.active_option_idx
                    proven = True
                    source = rec.source
                elif cur_sig[0] != rec.signature[0] and cur_sig[1] != rec.signature[1]:
                    active_idx = idx_b if rec.active_option_idx == idx_a else idx_a
                    proven = True
                    source = rec.source
                    for opt_idx, guid in ordered_opts:
                        st.proven_guid_states[(page.page_name, guid)] = (
                            ("on" if opt_idx == active_idx else "off"),
                            source,
                        )
                    st.proven_two_state[(page.page_name, gid)] = TwoStateRecord(
                        active_option_idx=active_idx, signature=cur_sig, source=source
                    )

            # Tier 4: Previously *proven* per-GUID state (order / dcs_param / pixel / elimination).
            if not proven:
                known_on = [
                    opt_idx
                    for opt_idx, guid in ordered_opts
                    if st.proven_guid_states.get((page.page_name, guid), (None, ""))[0] == "on"
                ]
                known_sources = [
                    st.proven_guid_states[(page.page_name, guid)][1]
                    for _, guid in ordered_opts
                    if (page.page_name, guid) in st.proven_guid_states
                ]
                all_known = bool(ordered_opts) and all(
                    (page.page_name, guid) in st.proven_guid_states for _, guid in ordered_opts
                )
                if kind == "pair" and 0 in opts_live:
                    cached = st.proven_guid_states.get((page.page_name, opts_live[0].raw.guid))
                    if cached:
                        active_idx = 0 if cached[0] == "on" else -1
                        proven = True
                        source = cached[1]
                elif all_known:
                    active_idxs = set(known_on)
                    active_idx = known_on[0] if len(known_on) == 1 else None
                    proven = True
                    source = known_sources[0] if known_sources else "proven"
                elif len(known_on) == 1:
                    active_idx = known_on[0]
                    proven = True
                    source = known_sources[0] if known_sources else "proven"

            if proven:
                # Remove any obsolete guess once concrete proof exists.
                st.guessed_groups.pop((page.page_name, gid), None)
            elif ambiguous:
                proven_off_idxs = {
                    opt_idx
                    for opt_idx, guid in ordered_opts
                    if st.proven_guid_states.get((page.page_name, guid), (None, ""))[0] == "off"
                }
                # Non-deterministic toggle: use best guess (or user tap), always keep "?" & tappable.
                guess = self._update_and_get_guess(st, page, group, ordered_opts, proven_off_idxs)
                active_idx = guess.active_option_idx
                source = guess.source

            # Anchor a single stationary "?" on the inward edge of the toggle group:
            # left-side groups get "?" on the right of the rightmost option;
            # right-side groups get "?" on the left of the leftmost option.
            opt_coords = [
                (opt_idx, it.schema_el.x, it.schema_el.y)
                for opt_idx, it in opts_live.items()
                if it.schema_el is not None
            ]
            if opt_coords:
                avg_x = sum(x for _, x, _ in opt_coords) / len(opt_coords)
                is_right_side = avg_x >= 0.5
                q_anchor_idx = (
                    min(opt_coords, key=lambda c: (round(c[1], 4), round(c[2], 4), c[0]))[0]
                    if is_right_side
                    else min(opt_coords, key=lambda c: (-round(c[1], 4), round(c[2], 4), c[0]))[0]
                )
            else:
                is_right_side = group.get("side") == "right"
                q_anchor_idx = min(opts_live.keys())
            q_side = "left" if is_right_side else "right"

            # Build per-element display overrides and metadata using exact schema variant styles.
            options_meta: list[dict[str, Any]] = []
            for opt_idx, it in sorted(opts_live.items()):
                if active_idxs is not None:
                    is_active: bool | None = opt_idx in active_idxs
                elif active_idx is None:
                    is_active = None
                elif kind == "pair":
                    is_active = active_idx == 0
                else:
                    is_active = opt_idx == active_idx

                if ambiguous:
                    toggle_state = "proven" if proven else "unproven"
                    user_tapped = (not proven and source == "user")
                    show_q = (not proven) and (opt_idx == q_anchor_idx)

                    patched_font = it.raw.patched.font if it.raw.patched is not None else None
                    font, invert = _get_variant_style(
                        page,
                        group,
                        opt_idx,
                        bool(is_active),
                        prefer_ctrl_suffix=prefer_ctrl_suffix,
                        patched_font=patched_font,
                    )
                    element_override[it.raw.index] = (
                        font,
                        invert,
                        toggle_state,
                        show_q,
                        q_side if show_q else None,
                        user_tapped,
                    )

                options_meta.append(
                    {
                        "option_idx": opt_idx,
                        "guid": it.raw.guid,
                        "text": format_display_text(it.raw.text).strip(),
                        "active": is_active,
                    }
                )

            if ambiguous and kind in ("multi", "cni_toggle", "pair"):
                resolved_groups[gid] = {
                    "group_id": gid,
                    "kind": kind,
                    "proven": proven,
                    "settled": proven,
                    "source": source,
                    "options": options_meta,
                }

        # Emit final ordered display elements.
        out_elements: list[dict[str, Any]] = []
        for item in match.aligned:
            raw = item.raw
            sch = item.schema_el
            if not raw.text and not (sch and sch.is_scratchpad):
                continue
            if sch is None:
                continue

            tg = sch.toggle_group
            group_id = tg["group_id"] if tg else None
            opt_idx = int(tg.get("option_idx", -1)) if tg else None
            if opt_idx == -1:
                opt_idx = None

            font = sch.font
            invert = sch.invert
            toggle_state: str | None = None
            show_q = False
            q_side: str | None = None
            user_tapped = False

            if raw.index in element_override:
                font, invert, toggle_state, show_q, q_side, user_tapped = element_override[raw.index]
            elif raw.patched is not None:
                # Non-toggle elements (e.g. INAV badge, ALIGN POS, TIME) get exact live style,
                # while preserving schema "small0" (tight pitch) that the 1-bit patched flag
                # cannot distinguish from "small" (and for tight all_lower "/" separators).
                is_small0_sep = sch.font == "small0" and tg is not None and tg.get("role") == "sep"
                if sch.font == "small0" and (raw.patched.font == "small" or is_small0_sep):
                    font = "small0"
                else:
                    font = raw.patched.font
                invert = raw.patched.invert

            if any(c == "scratch_error" for c in sch.controllers):
                font = "large"
                invert = True

            is_clickable_group = (
                group_id in resolved_groups
                and tg is not None
                and tg.get("role") in ("on", "off")
            )

            out_elements.append(
                {
                    "guid": raw.guid,
                    "text": format_display_text(raw.text),
                    "x": sch.x,
                    "y": sch.y,
                    "align": sch.align,
                    "font": font,
                    "invert": invert,
                    "group_id": group_id if is_clickable_group else None,
                    "option_idx": opt_idx if is_clickable_group else None,
                    "toggle_state": toggle_state if is_clickable_group else None,
                    "show_q": show_q if is_clickable_group else False,
                    "q_side": q_side if (is_clickable_group and show_q) else None,
                    "user_tapped": user_tapped if is_clickable_group else False,
                }
            )

        return out_elements, list(resolved_groups.values())
