"""Win32 Display Export pixel-probe highlight detector for DCS C-130J CNI-MU.

When the user enables Display Export mode (100% Integrity Check safe), DCS
renders small C-130J-only viewports (``C130J_PILOT_CNI`` and
``C130J_COPILOT_CNI``) at the lower-right of ``Viewports.Center``. This module
builds on the shared ``backend.screen_capture`` utilities to map
``cni_pages.json`` element coordinates onto exported pixels and commit
consensus ``"display_pixel"`` proofs to ``HighlightTracker``.
"""

from __future__ import annotations

import asyncio
import logging
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from aircraft.c130j.backend.schema import AlignedItem, CompiledElement, CompiledPage
from backend.config import (
    DEFAULT_DISPLAY_EXPORT_POLL_MS,
    DEFAULT_DISPLAY_EXPORT_SETTLE_MS,
    RuntimeSettings,
)
from backend.dcs_manager import is_display_export_installed
from backend.protocol import format_display_text
from backend.screen_capture import (
    CapturedStrip,
    ViewportRect,
    Win32DcsCapturer,
    find_monitor_setup_file,
    parse_monitor_setup_viewports,
)

logger = logging.getLogger(__name__)

# Schema normalization constants matching aircraft/c130j/tools/build_schema.py.
SCHEMA_WIDTH_M = 0.104
SCHEMA_Y_TOP_M = 0.0320
SCHEMA_Y_BOTTOM_M = -0.0410
SCHEMA_Y_NORM_MIN = 0.055
SCHEMA_Y_NORM_MAX = 0.945

# Empirically calibrated effective display span inside the exported viewport.
EFF_W_M = 0.1095
EFF_H_M = 0.0780

# Exact glyph dimensions in meters from CNI_MU/definitions.lua.
_FNT_BASE = 0.0058
_FNT_RATIO = 0.68
_FNT_SMALL = 0.0063 * 0.9 * 0.85  # 0.0048195 m
FONT_METRICS_M: dict[str, tuple[float, float]] = {
    "large": (_FNT_BASE, _FNT_BASE * _FNT_RATIO),
    "small": (_FNT_SMALL, _FNT_SMALL * (_FNT_RATIO + 0.15)),
    "small0": (_FNT_SMALL, _FNT_SMALL * _FNT_RATIO),
}

# Minimum viewport height (px) where direct pixel cap-height measurement is reliable.
HIGH_RES_HEIGHT_THRESHOLD = 140

# Require 2 agreeing captures spaced at least this far apart to lock a proof.
CONSENSUS_REQUIRED_VOTES = 2
MIN_VOTE_SPACING_SEC = 0.05

# C-130J MonitorSetup viewport names mapped to logical seat keys.
C130J_VIEWPORT_KEYS: dict[str, str] = {
    "C130J_PILOT_CNI": "pilot",
    "C130J_COPILOT_CNI": "copilot",
}


@dataclass(frozen=True)
class ElementBox:
    """Clamped pixel bounding box of one rendered CNI-MU text string."""

    x0: int
    y0: int
    x1: int
    y1: int
    vis_chars: int


@dataclass(frozen=True)
class BoxMetrics:
    """Green-signal measurements extracted from a single ``ElementBox``."""

    mean_g: float
    sum_g: float
    energy_per_char: float
    fill_ratio: float
    top_band_ratio: float
    cap_height_px: float | None
    peak_g: float


@dataclass(frozen=True)
class ProbeGroupOutcome:
    """Classification output for one toggle group on a single captured frame."""

    group_id: str
    kind: str
    proven: bool
    active_idxs: set[int] | None
    guess_idx: int | None
    signature: tuple[str, ...]
    # Populated when temporal self-comparison proves both GUIDs of a size-only pair.
    pair_both_guids: tuple[str, str] | None = None  # (on_guid, off_guid)


@dataclass
class FrameProbeReport:
    """Result of capturing and analyzing one seat's exported CNI-MU viewport."""

    status: str  # "ok" | "occluded" | "unreadable" | "disabled"
    outcomes: list[ProbeGroupOutcome] = field(default_factory=list)

# ---------------------------------------------------------------------------
# Coordinate projection & adaptive pixel classifiers
# ---------------------------------------------------------------------------


def schema_to_meters(schema_x: float, schema_y: float) -> tuple[float, float]:
    """Invert ``tools/build_schema.py`` normalization back to DCS meters.

    Args:
        schema_x: Normalized X coordinate in ``[0..1]``.
        schema_y: Normalized Y coordinate in ``[0..1]``.

    Returns:
        Tuple ``(x_m, y_m)`` in ``CNI_MU/definitions.lua`` meter coordinates.
    """
    x_m = (schema_x - 0.5) * SCHEMA_WIDTH_M
    ratio = (schema_y - SCHEMA_Y_NORM_MIN) / (SCHEMA_Y_NORM_MAX - SCHEMA_Y_NORM_MIN)
    y_m = SCHEMA_Y_TOP_M - ratio * (SCHEMA_Y_TOP_M - SCHEMA_Y_BOTTOM_M)
    return x_m, y_m


def element_to_box(
    el_x: float,
    el_y: float,
    align: str,
    font: str,
    text: str,
    vp_w: int,
    vp_h: int,
) -> ElementBox:
    """Compute the clamped pixel bounding box of a rendered CNI-MU text element.

    Args:
        el_x: Schema normalized X anchor.
        el_y: Schema normalized Y anchor.
        align: Alignment prefix (``"Left"``, ``"Center"``, or ``"Right"``).
        font: Font class (``"large"``, ``"small"``, or ``"small0"``).
        text: Actual runtime text (leading/trailing spaces affect box position).
        vp_w: Exported viewport width in pixels.
        vp_h: Exported viewport height in pixels.

    Returns:
        Pixel bounding box ``ElementBox``.
    """
    x_m, y_m = schema_to_meters(el_x, el_y)
    h_m, adv_m = FONT_METRICS_M.get(font, FONT_METRICS_M["large"])

    # Trim only the non-rendering side so leading/trailing alignment spaces preserve offset.
    n_total = len(text)
    if n_total == 0:
        return ElementBox(0, 0, 0, 0, 0)

    lead_spaces = n_total - len(text.lstrip(" "))
    trail_spaces = n_total - len(text.rstrip(" "))
    vis_chars = max(1, n_total - lead_spaces - trail_spaces)

    total_w_m = n_total * adv_m
    align_l = align.lower()
    if align_l.startswith("center"):
        x0_m = x_m - total_w_m * 0.5 + lead_spaces * adv_m
        x1_m = x_m + total_w_m * 0.5 - trail_spaces * adv_m
    elif align_l.startswith("right"):
        x1_m = x_m - trail_spaces * adv_m
        x0_m = x_m - total_w_m + lead_spaces * adv_m
    else:
        x0_m = x_m + lead_spaces * adv_m
        x1_m = x_m + total_w_m - trail_spaces * adv_m

    u0 = 0.5 + x0_m / EFF_W_M
    u1 = 0.5 + x1_m / EFF_W_M
    v_bot = 0.5 - y_m / EFF_H_M
    v_top = 0.5 - (y_m + h_m) / EFF_H_M

    # Use floor/ceil for tight coverage at low resolutions without dropping edge strokes.
    x0 = max(0, min(vp_w, int(u0 * vp_w)))
    x1 = max(x0, min(vp_w, int(u1 * vp_w + 0.999)))
    y0 = max(0, min(vp_h, int(v_top * vp_h)))
    y1 = max(y0, min(vp_h, int(v_bot * vp_h + 0.999)))
    return ElementBox(x0=x0, y0=y0, x1=x1, y1=y1, vis_chars=vis_chars)


def _pick_variant_el(page: CompiledPage, seqs: list[int], prefer_suffix: str | None = None) -> CompiledElement | None:
    """Select the best schema variant element for one option role."""
    cands = [page.elements[s] for s in seqs if s < len(page.elements)]
    if not cands:
        return None
    if prefer_suffix:
        for el in cands:
            if any(c.endswith(prefer_suffix) for c in el.controllers):
                return el
    return cands[0]


def _measure_box(
    strip: CapturedStrip,
    box: ElementBox,
    active_thresh: float,
    measure_cap_height: bool,
) -> BoxMetrics:
    """Measure adaptive green statistics inside ``box``.

    Args:
        strip: Captured viewport strip.
        box: Target element pixel box.
        active_thresh: Green-excess threshold for fill and cap-height checks.
        measure_cap_height: Whether to compute vertical pixel span (high-res only).

    Returns:
        ``BoxMetrics`` describing the box's signal intensity and geometry.
    """
    bw = box.x1 - box.x0
    bh = box.y1 - box.y0
    if bw <= 0 or bh <= 0 or box.vis_chars <= 0:
        return BoxMetrics(0.0, 0.0, 0.0, 0.0, 0.0, None, 0.0)

    w = strip.width
    g_buf = strip.green_excess
    sum_g = 0
    lit_px = 0
    peak_g = 0
    top_rows = max(1, (bh + 3) // 4)
    top_sum = 0
    row_has_ink: list[bool] = []

    for row_idx in range(bh):
        y = box.y0 + row_idx
        row_off = y * w
        row_peak = 0
        row_lit = 0
        for x in range(box.x0, box.x1):
            v = g_buf[row_off + x]
            sum_g += v
            if v > peak_g:
                peak_g = v
            if v > row_peak:
                row_peak = v
            if v >= active_thresh:
                lit_px += 1
                row_lit += 1
            if row_idx < top_rows:
                top_sum += v
        if measure_cap_height:
            row_has_ink.append(row_lit > 0 or row_peak >= active_thresh)

    area = bw * bh
    mean_g = sum_g / area
    fill_ratio = lit_px / area
    top_band_ratio = (top_sum / sum_g) if sum_g > 0 else 0.0

    cap_h: float | None = None
    if measure_cap_height and row_has_ink:
        ink_rows = [idx for idx, present in enumerate(row_has_ink) if present]
        if ink_rows:
            cap_h = float(ink_rows[-1] - ink_rows[0] + 1)

    return BoxMetrics(
        mean_g=mean_g,
        sum_g=float(sum_g),
        energy_per_char=sum_g / box.vis_chars,
        fill_ratio=fill_ratio,
        top_band_ratio=top_band_ratio,
        cap_height_px=cap_h,
        peak_g=float(peak_g),
    )


def check_viewport_readable(strip: CapturedStrip) -> tuple[bool, float, float]:
    """Verify the viewport shows a live black-background CNI display.

    Rejects black/off screens, loading screens, menus, and non-black occlusion
    so downstream classifiers never emit false proofs.

    Args:
        strip: Captured single-seat viewport strip.

    Returns:
        Tuple ``(readable, peak_g, bg_g_median)``.
    """
    n_px = strip.width * strip.height
    if n_px < 100:
        return False, 0.0, 0.0

    # Sample background coarsely for speed (every ~4 pixels).
    step = max(1, n_px // 2400)
    bg_g_samples = strip.green_excess[::step]
    bg_rb_samples = strip.max_rb[::step]
    bg_g_med = float(statistics.median(bg_g_samples))
    bg_rb_med = float(statistics.median(bg_rb_samples))

    if bg_g_med > 5.0 or bg_rb_med > 15.0:
        return False, 0.0, bg_g_med

    # Average top ~0.5% brightest green-excess pixels (at least 8 pixels).
    top_k = max(8, n_px // 200)
    sorted_g = sorted(strip.green_excess, reverse=True)
    peak_g = sum(sorted_g[:top_k]) / top_k
    if peak_g < 8.0:
        return False, peak_g, bg_g_med

    return True, peak_g, bg_g_med


@dataclass
class _PairSizeObservation:
    """Running brightness-normalized energy history for one GUID of a size-only pair."""

    norm_energy: float
    top_band_ratio: float
    samples: int = 1


class ViewportPixelAnalyzer:
    """Stateless-per-frame classifier plus lightweight temporal size-pair memory."""

    def __init__(self) -> None:
        """Initialize per-seat observation memory for single-element size-only pairs."""
        # Map (seat, page_name, group_id) -> { guid: _PairSizeObservation }
        self._pair_obs: dict[tuple[str, str, str], dict[str, _PairSizeObservation]] = {}

    def clear_page(self, seat: str, page_name: str) -> None:
        """Forget temporal size observations for ``(seat, page_name)`` on page rebuild."""
        self._pair_obs = {
            k: v for k, v in self._pair_obs.items() if not (k[0] == seat and k[1] == page_name)
        }

    def clear_all(self) -> None:
        """Clear all stored temporal size observations."""
        self._pair_obs.clear()

    def analyze_frame(
        self,
        seat: str,
        strip: CapturedStrip,
        page: CompiledPage,
        aligned: list[AlignedItem],
        *,
        target_group_ids: set[str] | None = None,
        prefer_ctrl_suffix: str | None = None,
        min_obs_samples: int = 2,
    ) -> FrameProbeReport:
        """Analyze one seat's captured viewport against its aligned page schema.

        Args:
            seat: Seat name (``"pilot"`` or ``"copilot"``).
            strip: Captured single-seat viewport image.
            page: Matched schema page.
            aligned: Aligned live elements for this frame.
            target_group_ids: Optional filter restricting analysis to unresolved groups.
            prefer_ctrl_suffix: Optional ``"_p"`` / ``"_cp"`` preference for INAV pages.
            min_obs_samples: Minimum stable readings per GUID before temporal
                size-pair self-comparison locks a proof.

        Returns:
            ``FrameProbeReport`` containing status and per-group outcomes.
        """
        readable, peak_g, _bg_med = check_viewport_readable(strip)
        if not readable:
            return FrameProbeReport(status="unreadable", outcomes=[])

        high_res = strip.height >= HIGH_RES_HEIGHT_THRESHOLD
        active_thresh = max(4.0, 0.35 * peak_g)

        # Gather same-page reference metrics from non-toggle, non-inverted static elements.
        plain_means: list[float] = []
        plain_large_epcs: list[float] = []
        plain_small_epcs: list[float] = []
        plain_all_epcs: list[float] = []
        large_caps: list[float] = []
        small_caps: list[float] = []

        for item in aligned:
            sch = item.schema_el
            if sch is None or sch.toggle_group is not None or sch.invert:
                continue
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                continue
            # Skip wide dash divider lines because dashes have minimal vertical ink.
            if set(txt.strip()) <= {"-", "—", " "}:
                continue
            box = element_to_box(sch.x, sch.y, sch.align, sch.font, txt, strip.width, strip.height)
            metrics = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)
            if metrics.peak_g < 4.0:
                continue
            plain_means.append(metrics.mean_g)
            plain_all_epcs.append(metrics.energy_per_char)
            if sch.font == "large":
                plain_large_epcs.append(metrics.energy_per_char)
                if metrics.cap_height_px is not None:
                    large_caps.append(metrics.cap_height_px)
            else:
                plain_small_epcs.append(metrics.energy_per_char)
                if metrics.cap_height_px is not None:
                    small_caps.append(metrics.cap_height_px)

        plain_ref_mean = statistics.median(plain_means) if plain_means else 0.0
        plain_large_epc = statistics.median(plain_large_epcs) if plain_large_epcs else 0.0
        plain_small_epc = statistics.median(plain_small_epcs) if plain_small_epcs else 0.0
        plain_ref_epc = statistics.median(plain_all_epcs) if plain_all_epcs else 0.0
        large_cap_h = statistics.median(large_caps) if large_caps else 0.0
        small_cap_h = statistics.median(small_caps) if small_caps else 0.0

        # Brightness normalization anchor used by temporal size-pair comparison.
        brt_scale = plain_ref_epc if plain_ref_epc > 5.0 else peak_g

        # Group aligned live toggle options by group_id.
        group_items: dict[str, dict[int, AlignedItem]] = {}
        for item in aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            opt_idx = int(tg.get("option_idx", -1))
            if tg.get("role") in ("on", "off") and opt_idx >= 0:
                group_items.setdefault(tg["group_id"], {})[opt_idx] = item

        outcomes: list[ProbeGroupOutcome] = []
        for gid, group in page.toggle_groups.items():
            if target_group_ids is not None and gid not in target_group_ids:
                continue
            opts_live = group_items.get(gid, {})
            if not opts_live:
                continue

            kind = str(group.get("kind", ""))
            ordered_opts = sorted((idx, it.raw.guid) for idx, it in opts_live.items())
            sig = tuple(g for _, g in ordered_opts)
            opt_defs = {int(o["option_idx"]): o for o in group.get("options", [])}

            has_inv_diff = False
            has_size_diff = False
            opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]] = {}
            for opt_idx in opts_live:
                od = opt_defs.get(opt_idx)
                on_el = _pick_variant_el(page, od["seqs"]["on"], prefer_ctrl_suffix) if od else None
                off_el = _pick_variant_el(page, od["seqs"]["off"], prefer_ctrl_suffix) if od else None
                opt_variants[opt_idx] = (on_el, off_el)
                if on_el is not None and off_el is not None:
                    if on_el.invert != off_el.invert:
                        has_inv_diff = True
                    if (on_el.font == "large") != (off_el.font == "large"):
                        has_size_diff = True

            if has_inv_diff:
                out = self._classify_inverted_group(
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    peak_g,
                    plain_ref_mean,
                )
                if out is not None:
                    outcomes.append(out)
            elif has_size_diff and len(opts_live) >= 2:
                out = self._classify_comparative_size_group(
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    high_res,
                )
                if out is not None:
                    outcomes.append(out)
            elif has_size_diff and len(opts_live) == 1:
                out = self._classify_single_size_pair(
                    seat,
                    page.page_name,
                    strip,
                    gid,
                    kind,
                    sig,
                    opts_live,
                    opt_variants,
                    active_thresh,
                    high_res,
                    brt_scale,
                    plain_large_epc,
                    plain_small_epc,
                    plain_ref_epc,
                    large_cap_h,
                    small_cap_h,
                    min_obs_samples=min_obs_samples,
                )
                if out is not None:
                    outcomes.append(out)

        return FrameProbeReport(status="ok", outcomes=outcomes)

    def _classify_inverted_group(
        self,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        peak_g: float,
        plain_ref_mean: float,
    ) -> ProbeGroupOutcome | None:
        """Classify an inverted-box toggle group (supports multi-line and multi-active)."""
        metrics_by_opt: dict[int, BoxMetrics] = {}
        opt_states: dict[int, bool | None] = {}

        for opt_idx, item in opts_live.items():
            on_el, off_el = opt_variants[opt_idx]
            ref_el = on_el if on_el is not None else item.schema_el
            if ref_el is None:
                return None
            # For toggles that are both inverted and sized, measure using the inverted
            # (usually large) box so the green background fill stays inside the bounds.
            box_el = on_el if (on_el is not None and on_el.invert) else ref_el
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                return None
            box = element_to_box(box_el.x, box_el.y, box_el.align, box_el.font, txt, strip.width, strip.height)
            # Use a slightly softer fill threshold so dimmed boxes still measure solidly.
            m = _measure_box(strip, box, active_thresh=max(4.0, 0.30 * peak_g), measure_cap_height=False)
            metrics_by_opt[opt_idx] = m

            is_inv_hi = m.fill_ratio >= 0.45 and (
                plain_ref_mean <= 0.0 or m.mean_g >= max(7.0, 1.85 * plain_ref_mean)
            )
            # Allow slight extra fill (<= 0.34) for narrow 2-char options adjacent to "/" separators.
            is_plain_lo = m.fill_ratio <= 0.34 and (
                plain_ref_mean <= 0.0 or m.mean_g <= max(plain_ref_mean * 1.45, 0.45 * peak_g)
            )
            if is_inv_hi and not is_plain_lo:
                opt_states[opt_idx] = True
            elif is_plain_lo and not is_inv_hi:
                opt_states[opt_idx] = False
            else:
                opt_states[opt_idx] = None

        # Primary path: every option classified cleanly on its own (works for 0, 1, or N active).
        if all(val is not None for val in opt_states.values()):
            active_idxs: set[int] = set()
            for opt_idx, is_inv in opt_states.items():
                on_el, _ = opt_variants[opt_idx]
                expects_inv = on_el.invert if on_el is not None else True
                if is_inv == expects_inv:
                    active_idxs.add(opt_idx)
            return ProbeGroupOutcome(
                group_id=gid,
                kind=kind,
                proven=True,
                active_idxs=active_idxs,
                guess_idx=None,
                signature=sig,
            )

        # Fallback contrast path for multi-option groups when one or more options stand far apart.
        if len(opts_live) >= 2:
            ranked = sorted(metrics_by_opt.items(), key=lambda kv: kv[1].fill_ratio, reverse=True)
            best_m = ranked[0][1]
            if best_m.fill_ratio >= 0.42:
                # Find the largest multiplicative gap between adjacent sorted fill ratios.
                best_split = -1
                best_ratio = 0.0
                for i in range(len(ranked) - 1):
                    hi_m = ranked[i][1]
                    lo_m = ranked[i + 1][1]
                    fill_r = hi_m.fill_ratio / max(0.01, lo_m.fill_ratio)
                    mean_r = hi_m.mean_g / max(0.1, lo_m.mean_g)
                    if fill_r >= 1.8 and mean_r >= 1.8 and min(fill_r, mean_r) > best_ratio:
                        best_ratio = min(fill_r, mean_r)
                        best_split = i
                # Relaxed single-winner fallback for 2+, 3+, or 4+ option mutually exclusive
                # groups when dense plain letters (e.g. MOM at 120x80) blur slightly upward.
                if best_split < 0:
                    sec_m = ranked[1][1]
                    fill_r = best_m.fill_ratio / max(0.01, sec_m.fill_ratio)
                    mean_r = best_m.mean_g / max(0.1, sec_m.mean_g)
                    if (
                        best_m.fill_ratio >= 0.45
                        and sec_m.fill_ratio < 0.45
                        and (best_m.fill_ratio - sec_m.fill_ratio) >= 0.15
                        and fill_r >= 1.45
                        and mean_r >= 1.45
                    ):
                        best_split = 0
                if best_split >= 0:
                    inv_set = {ranked[i][0] for i in range(best_split + 1)}
                    active_idxs = set()
                    for opt_idx in opts_live:
                        on_el, _ = opt_variants[opt_idx]
                        expects_inv = on_el.invert if on_el is not None else True
                        if (opt_idx in inv_set) == expects_inv:
                            active_idxs.add(opt_idx)
                    return ProbeGroupOutcome(
                        group_id=gid,
                        kind=kind,
                        proven=True,
                        active_idxs=active_idxs,
                        guess_idx=None,
                        signature=sig,
                    )

        return None

    def _classify_comparative_size_group(
        self,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        high_res: bool,
    ) -> ProbeGroupOutcome | None:
        """Classify a multi-option size-only group by comparing siblings on the same frame."""
        metrics_by_opt: dict[int, BoxMetrics] = {}
        for opt_idx, item in opts_live.items():
            on_el, off_el = opt_variants[opt_idx]
            large_el = on_el if (on_el is not None and on_el.font == "large") else off_el
            if large_el is None:
                return None
            txt = format_display_text(item.raw.text)
            if not txt.strip():
                return None
            box = element_to_box(large_el.x, large_el.y, large_el.align, "large", txt, strip.width, strip.height)
            metrics_by_opt[opt_idx] = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)

        if len(metrics_by_opt) < 2:
            return None

        # At high resolution, direct cap-height gap is the cleanest signal.
        if high_res:
            cap_ranked = sorted(
                ((idx, m.cap_height_px or 0.0) for idx, m in metrics_by_opt.items()),
                key=lambda kv: kv[1],
                reverse=True,
            )
            if cap_ranked[0][1] - cap_ranked[1][1] >= 1.5:
                large_idx = cap_ranked[0][0]
                return self._build_size_group_outcome(gid, kind, sig, opts_live, opt_variants, large_idx)

        epc_ranked = sorted(metrics_by_opt.items(), key=lambda kv: kv[1].energy_per_char, reverse=True)
        best_idx, best_m = epc_ranked[0]
        _sec_idx, sec_m = epc_ranked[1]
        if sec_m.energy_per_char <= 0.1 or best_m.energy_per_char <= 0.1:
            return None

        epc_ratio = best_m.energy_per_char / sec_m.energy_per_char
        if epc_ratio >= 1.30 or (epc_ratio >= 1.22 and best_m.top_band_ratio >= sec_m.top_band_ratio):
            return self._build_size_group_outcome(gid, kind, sig, opts_live, opt_variants, best_idx)

        return None

    def _build_size_group_outcome(
        self,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        large_idx: int,
    ) -> ProbeGroupOutcome:
        """Convert the detected largest option index into an active-option set."""
        active_idxs: set[int] = set()
        for opt_idx in opts_live:
            on_el, _ = opt_variants[opt_idx]
            on_is_large = on_el.font == "large" if on_el is not None else True
            is_large = opt_idx == large_idx
            if is_large == on_is_large:
                active_idxs.add(opt_idx)
        return ProbeGroupOutcome(
            group_id=gid,
            kind=kind,
            proven=True,
            active_idxs=active_idxs,
            guess_idx=None,
            signature=sig,
        )

    def _classify_single_size_pair(
        self,
        seat: str,
        page_name: str,
        strip: CapturedStrip,
        gid: str,
        kind: str,
        sig: tuple[str, ...],
        opts_live: dict[int, AlignedItem],
        opt_variants: dict[int, tuple[CompiledElement | None, CompiledElement | None]],
        active_thresh: float,
        high_res: bool,
        brt_scale: float,
        plain_large_epc: float,
        plain_small_epc: float,
        plain_ref_epc: float,
        large_cap_h: float,
        small_cap_h: float,
        *,
        min_obs_samples: int,
    ) -> ProbeGroupOutcome | None:
        """Classify a single-element size-only ``pair`` toggle.

        Uses three progressively stronger strategies:
        1. Direct cap-height comparison against page anchors when ``height >= 140``.
        2. Temporal self-comparison across two distinct GUIDs (works at ``120×80``).
        3. Same-page pixel best guess (keeps ``?`` and remains tappable).
        """
        opt_idx, item = next(iter(opts_live.items()))
        on_el, off_el = opt_variants[opt_idx]
        if on_el is None or off_el is None:
            return None
        large_el = on_el if on_el.font == "large" else off_el
        on_is_large = on_el.font == "large"
        txt = format_display_text(item.raw.text)
        if not txt.strip():
            return None

        box = element_to_box(large_el.x, large_el.y, large_el.align, "large", txt, strip.width, strip.height)
        m = _measure_box(strip, box, active_thresh, measure_cap_height=high_res)
        if m.peak_g < 4.0:
            return None

        # Strategy 1: Direct high-res cap-height proof.
        if (
            high_res
            and m.cap_height_px is not None
            and large_cap_h > 0.0
            and small_cap_h > 0.0
            and (large_cap_h - small_cap_h) >= 1.2
        ):
            d_large = abs(m.cap_height_px - large_cap_h)
            d_small = abs(m.cap_height_px - small_cap_h)
            if abs(d_large - d_small) >= 0.4:
                is_large = d_large < d_small
                is_on = is_large == on_is_large
                return ProbeGroupOutcome(
                    group_id=gid,
                    kind=kind,
                    proven=True,
                    active_idxs={0} if is_on else set(),
                    guess_idx=None,
                    signature=sig,
                )

        # Strategy 2: Temporal self-comparison across the pair's two distinct GUIDs.
        obs_key = (seat, page_name, gid)
        guid = item.raw.guid
        norm_e = m.energy_per_char / max(1.0, brt_scale)
        bucket = self._pair_obs.setdefault(obs_key, {})
        prev = bucket.get(guid)
        if prev is None:
            bucket[guid] = _PairSizeObservation(norm_e, m.top_band_ratio, samples=1)
        else:
            # Smooth small frame-to-frame noise with an exponential moving average.
            alpha = 0.5
            prev.norm_energy = (1.0 - alpha) * prev.norm_energy + alpha * norm_e
            prev.top_band_ratio = (1.0 - alpha) * prev.top_band_ratio + alpha * m.top_band_ratio
            prev.samples += 1

        if len(bucket) >= 2:
            ready = [(g, o) for g, o in bucket.items() if o.samples >= min_obs_samples]
            if len(ready) >= 2:
                ready.sort(key=lambda kv: kv[1].norm_energy, reverse=True)
                hi_g, hi_o = ready[0]
                lo_g, lo_o = ready[-1]
                ratio = hi_o.norm_energy / max(1e-4, lo_o.norm_energy)
                if ratio >= 1.25 or (ratio >= 1.18 and hi_o.top_band_ratio >= lo_o.top_band_ratio):
                    on_guid, off_guid = (hi_g, lo_g) if on_is_large else (lo_g, hi_g)
                    cur_is_on = guid == on_guid
                    self._pair_obs.pop(obs_key, None)
                    return ProbeGroupOutcome(
                        group_id=gid,
                        kind=kind,
                        proven=True,
                        active_idxs={0} if cur_is_on else set(),
                        guess_idx=None,
                        signature=sig,
                        pair_both_guids=(on_guid, off_guid),
                    )

        # Strategy 3: Initial best guess using same-page large/small anchors (keeps "?").
        guessed_large: bool | None = None
        if plain_large_epc > 0.0 and plain_small_epc > 0.0 and plain_large_epc > plain_small_epc:
            mid = 0.5 * (plain_large_epc + plain_small_epc)
            guessed_large = m.energy_per_char >= mid
        elif plain_ref_epc > 0.0:
            # Without both anchors, compare gently against the page's plain-text median.
            if m.energy_per_char >= 1.25 * plain_ref_epc:
                guessed_large = True
            elif m.energy_per_char <= 0.80 * plain_ref_epc:
                guessed_large = False

        if guessed_large is not None:
            guessed_on = guessed_large == on_is_large
            return ProbeGroupOutcome(
                group_id=gid,
                kind=kind,
                proven=False,
                active_idxs=None,
                guess_idx=0 if guessed_on else -1,
                signature=sig,
            )
        return None


# ---------------------------------------------------------------------------
# Async Display Probe Coordinator
# ---------------------------------------------------------------------------


@dataclass
class _SeatPendingFrame:
    """Latest vanilla frame snapshot queued for pixel probing."""

    page: CompiledPage
    aligned: list[AlignedItem]
    unresolved_ids: set[str]
    prefer_ctrl_suffix: str | None
    updated_at: float
    signature_key: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass
class _ConsensusVote:
    """Tracks consecutive agreeing captures for one toggle group signature."""

    active_idxs: frozenset[int]
    votes: int
    last_vote_time: float


class DisplayProbeManager:
    """Coordinates background Win32 viewport capture and consensus voting."""

    def __init__(
        self,
        settings: RuntimeSettings,
        on_results: Callable[[str, list[ProbeGroupOutcome]], None],
        *,
        capturer: Win32DcsCapturer | None = None,
        analyzer: ViewportPixelAnalyzer | None = None,
    ) -> None:
        """Initialize the probe coordinator without starting background work yet.

        Args:
            settings: Active runtime settings (Saved Games path, overrides, timings).
            on_results: Callback invoked on the asyncio loop with ``(seat, outcomes)``
                whenever new consensus proofs or pixel guesses are ready.
            capturer: Optional injected capturer (for offline tests).
            analyzer: Optional injected analyzer (for offline tests).
        """
        self._settings = settings
        self._on_results = on_results
        self._capturer = capturer if capturer is not None else Win32DcsCapturer()
        self._analyzer = analyzer if analyzer is not None else ViewportPixelAnalyzer()

        self._poll_sec = max(0.1, (settings.display_export_poll_ms or DEFAULT_DISPLAY_EXPORT_POLL_MS) / 1000.0)
        self._settle_sec = max(0.0, (settings.display_export_settle_ms or DEFAULT_DISPLAY_EXPORT_SETTLE_MS) / 1000.0)

        self._saved_games_dir: Path | None = (
            Path(settings.dcs_saved_games_dir) if settings.dcs_saved_games_dir else None
        )
        self._enabled = self._compute_enabled()
        self._status: str = "idle" if self._enabled else "disabled"

        # MonitorSetup rect cache keyed by (file_path, mtime, client_w, client_h).
        self._cached_mon_key: tuple[str, float, int, int] | None = None
        self._cached_viewports: dict[str, ViewportRect] = {}

        # Per-seat pending frame and consensus voting state.
        self._pending: dict[str, _SeatPendingFrame] = {}
        self._votes: dict[tuple[str, str, str, tuple[str, ...]], _ConsensusVote] = {}
        self._task: asyncio.Task[None] | None = None
        self._wake_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopped = False

    def _signal_wake(self) -> None:
        """Wake the async probe loop safely from either the event loop or GUI thread."""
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

    def _compute_enabled(self) -> bool:
        """Determine whether Display Export probing should be active."""
        if self._settings.display_export_enabled is False:
            return False
        if self._settings.display_export_enabled is True:
            return True
        return is_display_export_installed(self._saved_games_dir, aircraft_id="c130j")

    @property
    def enabled(self) -> bool:
        """True when Display Export probing is enabled (auto-detected or forced on)."""
        return self._enabled

    @property
    def status(self) -> str:
        """Current probe health (``disabled``, ``idle``, ``active``, ``occluded``, ``unreadable``)."""
        if not self._enabled:
            return "disabled"
        return self._status

    def refresh_config(self, saved_games_dir: Path | None = None) -> None:
        """Re-evaluate auto-enable status and clear cached MonitorSetup rects.

        Args:
            saved_games_dir: Optional updated DCS ``Saved Games`` directory from GUI.
        """
        if saved_games_dir is not None:
            self._saved_games_dir = saved_games_dir
        self._cached_mon_key = None
        self._cached_viewports = {}
        self._enabled = self._compute_enabled()
        if not self._enabled:
            self._status = "disabled"
            self._pending.clear()
            self._votes.clear()
        elif self._status == "disabled":
            self._status = "idle"
        self._signal_wake()

    def clear_page(self, seat: str, page_name: str) -> None:
        """Invalidate consensus votes and size observations for a rebuilt page."""
        self._votes = {
            k: v for k, v in self._votes.items() if not (k[0] == seat and k[1] == page_name)
        }
        self._analyzer.clear_page(seat, page_name)

    def start(self) -> None:
        """Start the background probe loop on the running asyncio event loop."""
        if self._task is not None and not self._task.done():
            return
        self._stopped = False
        self._loop = asyncio.get_running_loop()
        self._wake_event = asyncio.Event()
        self._task = asyncio.create_task(self._run_loop(), name="display-probe")

    async def stop(self) -> None:
        """Cancel and await the background probe loop cleanly."""
        self._stopped = True
        self._signal_wake()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._loop = None

    def submit_frame(
        self,
        seat: str,
        page: CompiledPage,
        aligned: list[AlignedItem],
        unresolved_ids: set[str],
        prefer_ctrl_suffix: str | None = None,
    ) -> None:
        """Queue the latest vanilla frame's unresolved toggle groups for probing.

        Args:
            seat: CNI-MU seat name (``"pilot"`` or ``"copilot"``).
            page: Matched schema page.
            aligned: Ordered aligned elements.
            unresolved_ids: Toggle group IDs not yet concretely proven.
            prefer_ctrl_suffix: Optional ``"_p"`` / ``"_cp"`` preference for INAV pages.
        """
        if not self._enabled:
            return
        if not unresolved_ids:
            self._pending.pop(seat, None)
            if not self._pending:
                self._status = "idle"
            return

        # Build a lightweight signature key so we only reset settle time on real changes.
        sigs: dict[str, list[tuple[int, str]]] = {}
        for item in aligned:
            sch = item.schema_el
            if sch is None or not sch.toggle_group:
                continue
            tg = sch.toggle_group
            gid = tg.get("group_id")
            opt_idx = int(tg.get("option_idx", -1))
            if gid in unresolved_ids and tg.get("role") in ("on", "off") and opt_idx >= 0:
                sigs.setdefault(gid, []).append((opt_idx, item.raw.guid))

        sig_key = tuple(
            sorted((gid, tuple(g for _, g in sorted(entries))) for gid, entries in sigs.items())
        )
        now = time.monotonic()
        prev = self._pending.get(seat)
        updated_at = prev.updated_at if (prev is not None and prev.signature_key == sig_key) else now

        self._pending[seat] = _SeatPendingFrame(
            page=page,
            aligned=aligned,
            unresolved_ids=set(unresolved_ids),
            prefer_ctrl_suffix=prefer_ctrl_suffix,
            updated_at=updated_at,
            signature_key=sig_key,
        )
        self._signal_wake()

    def _resolve_viewports(self, client_w: int, client_h: int) -> dict[str, ViewportRect]:
        """Load and cache exported CNI viewport rectangles for the active MonitorSetup."""
        target = find_monitor_setup_file(self._saved_games_dir)
        if target is None:
            return {}

        try:
            mtime = target.stat().st_mtime
        except OSError:
            return {}

        cache_key = (str(target), mtime, client_w, client_h)
        if self._cached_mon_key == cache_key:
            return self._cached_viewports

        try:
            lua_text = target.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}

        rects = parse_monitor_setup_viewports(lua_text, client_w, client_h, C130J_VIEWPORT_KEYS)
        self._cached_mon_key = cache_key
        self._cached_viewports = rects
        return rects

    def _capture_and_analyze_once(
        self,
        pending_snapshot: dict[str, _SeatPendingFrame],
    ) -> tuple[str, dict[str, list[ProbeGroupOutcome]]]:
        """Run one synchronous Win32 capture + analysis pass (executed off the event loop)."""
        dcs_info = self._capturer.find_dcs_client_rect()
        if dcs_info is None:
            return "occluded", {}

        _hwnd, dcs_pid, client_rect = dcs_info
        vp_map = self._resolve_viewports(client_rect.width, client_rect.height)
        if not vp_map:
            return "unreadable", {}

        # Filter to seats that exist in both pending_snapshot and MonitorSetup.
        active_seats = [s for s in pending_snapshot if s in vp_map]
        if not active_seats:
            return "unreadable", {}

        # Check occlusion per strip and compute tight bounding box covering non-occluded strips.
        clear_rects: dict[str, ViewportRect] = {}
        saw_occluded = False
        for seat in active_seats:
            rel = vp_map[seat]
            screen_rect = ViewportRect(
                x=client_rect.x + rel.x,
                y=client_rect.y + rel.y,
                width=rel.width,
                height=rel.height,
            )
            if (
                rel.x < 0
                or rel.y < 0
                or rel.right > client_rect.width
                or rel.bottom > client_rect.height
            ):
                saw_occluded = True
                continue
            if self._capturer.is_rect_occluded(screen_rect, dcs_pid):
                saw_occluded = True
                continue
            clear_rects[seat] = screen_rect

        if not clear_rects:
            return "occluded", {}

        union_x0 = min(r.x for r in clear_rects.values())
        union_y0 = min(r.y for r in clear_rects.values())
        union_x1 = max(r.right for r in clear_rects.values())
        union_y1 = max(r.bottom for r in clear_rects.values())
        union_rect = ViewportRect(union_x0, union_y0, union_x1 - union_x0, union_y1 - union_y0)

        union_strip = self._capturer.capture_rect(union_rect)
        if union_strip is None:
            return "unreadable", {}

        per_seat: dict[str, list[ProbeGroupOutcome]] = {}
        saw_ok = False
        saw_unreadable = False
        for seat, s_rect in clear_rects.items():
            sub_rect = ViewportRect(
                x=s_rect.x - union_rect.x,
                y=s_rect.y - union_rect.y,
                width=s_rect.width,
                height=s_rect.height,
            )
            seat_strip = union_strip.crop(sub_rect)
            snap = pending_snapshot[seat]
            report = self._analyzer.analyze_frame(
                seat,
                seat_strip,
                snap.page,
                snap.aligned,
                target_group_ids=snap.unresolved_ids,
                prefer_ctrl_suffix=snap.prefer_ctrl_suffix,
            )
            if report.status == "ok":
                saw_ok = True
                per_seat[seat] = report.outcomes
            else:
                saw_unreadable = True

        if saw_ok:
            return "active", per_seat
        if saw_unreadable:
            return "unreadable", {}
        return ("occluded" if saw_occluded else "idle"), {}

    def _apply_consensus(
        self,
        seat: str,
        page_name: str,
        outcomes: list[ProbeGroupOutcome],
        now: float,
    ) -> list[ProbeGroupOutcome]:
        """Require 2 agreeing captures before emitting a concrete ``display_pixel`` proof.

        Soft pixel guesses (``proven=False``) are forwarded immediately so the UI
        shows a smart initial default with ``?``.
        """
        ready: list[ProbeGroupOutcome] = []
        for out in outcomes:
            if not out.proven:
                ready.append(out)
                continue

            # Temporal self-comparison already required multiple stable samples per GUID.
            if out.pair_both_guids is not None:
                ready.append(out)
                continue

            if out.active_idxs is None:
                continue
            vote_key = (seat, page_name, out.group_id, out.signature)
            active_frozen = frozenset(out.active_idxs)
            prev = self._votes.get(vote_key)
            if prev is None or prev.active_idxs != active_frozen:
                self._votes[vote_key] = _ConsensusVote(
                    active_idxs=active_frozen,
                    votes=1,
                    last_vote_time=now,
                )
                continue

            if (now - prev.last_vote_time) < MIN_VOTE_SPACING_SEC:
                continue
            prev.votes += 1
            prev.last_vote_time = now
            if prev.votes >= CONSENSUS_REQUIRED_VOTES:
                ready.append(out)
                self._votes.pop(vote_key, None)

        return ready

    async def _run_loop(self) -> None:
        """Sleep efficiently when idle and probe unresolved vanilla frames off-thread."""
        assert self._wake_event is not None
        while not self._stopped:
            if not self._enabled or not self._pending:
                self._status = "idle" if self._enabled else "disabled"
                self._wake_event.clear()
                await self._wake_event.wait()
                continue

            now = time.monotonic()
            # Respect settle delay for freshly changed signatures before capturing.
            wait_needed = 0.0
            ready_snapshot: dict[str, _SeatPendingFrame] = {}
            for seat, snap in list(self._pending.items()):
                age = now - snap.updated_at
                if age < self._settle_sec:
                    wait_needed = max(wait_needed, self._settle_sec - age)
                else:
                    ready_snapshot[seat] = snap

            if not ready_snapshot:
                await asyncio.sleep(max(0.01, wait_needed))
                continue

            status, per_seat = await asyncio.to_thread(self._capture_and_analyze_once, ready_snapshot)
            self._status = status

            check_time = time.monotonic()
            for seat, outcomes in per_seat.items():
                snap = ready_snapshot.get(seat)
                if snap is None or not outcomes:
                    continue
                emitted = self._apply_consensus(seat, snap.page.page_name, outcomes, check_time)
                if emitted:
                    self._on_results(seat, emitted)

            # Fast second-vote pacing when waiting for consensus, otherwise normal poll_ms.
            sleep_sec = 0.07 if (status == "active" and self._votes) else self._poll_sec
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                pass
