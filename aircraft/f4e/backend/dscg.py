"""ReShade DX11 capture adapter for the F-4E WSO DSCG (AN/ASQ-45) display.

DCS draws the rear-seat DSCG page (range arcs, azimuth lines, sweep, contacts
and the range read-out) into its own 1024 x 1024 R11G11B10 render target.  The
cockpit shader composites that target with the ``DSCG_WSO_texture`` bake, so
the MonitorSetup viewport only ever contains the green bake.  The shared
ReShade service in :mod:`backend.reshade` copies the real target into shared
memory and this adapter identifies the WSO one and checks every frame.

Identity evidence (F-4E-45MC, DCS 2.9):

* All radar/RWR pages are 1024 x 1024 ``R11G11B10_FLOAT`` views bound once per
  frame.  The five DSCG-related targets bind at consecutive positions
  (pilot symbology first, WSO last) while the two RWR targets sit later in
  the frame.  Candidates are taken from the longest run of consecutive bind
  positions, so the RWR pair is never probed.
* Inside that run the rear-seat copy binds last (the front-seat copy binds
  earlier).  Switching the WSO ``screen_mode`` selector to OFF blanks only the
  rear-seat target; the front-seat copy keeps drawing.
* RWR targets draw inside a ~200 px circle while a radar page spans the full
  width, and an idle (OFF/TV) page is fully black.  Frames narrower than
  400 px are rejected so a mis-ranked RWR target can never replace the DSCG
  picture.

The selection policy is deliberately sticky: the preferred (highest bind)
view stays selected while it exists in the catalog, through pauses, blank
pages and transient read-back failures.  It only falls back to the next
candidate after the preferred view has kept failing for ``_GRACE_S`` seconds
or has disappeared.  Blank frames are accepted only from the preferred view,
so a paused game can never latch onto one of the always-black look-alike
targets.
"""

from __future__ import annotations

import time
from typing import Any, Iterable

_RADAR_SIZE = 1024
#: DXGI formats used by the cockpit indicator targets: R16G16B16A16_* (10/11),
#: R11G11B10_FLOAT (26) and R8G8B8A8_UNORM (28).
_RADAR_FORMATS = frozenset({10, 11, 26, 28})
_MAX_AGE = 30
_ROW_STEP = 16
_MIN_EXTENT = 400
_LUMA_THRESHOLD = 8
_MIN_CLUSTER = 2
_GRACE_S = 3.0
_MASK = bytes(0 if value <= _LUMA_THRESHOLD else 1 for value in range(256))


def _eligible(row: Any) -> bool:
    """True for a square indicator target that is active in this frame."""
    return (
        row.width == _RADAR_SIZE
        and row.height == _RADAR_SIZE
        and row.samples == 1
        and row.format in _RADAR_FORMATS
        and row.age <= _MAX_AGE
    )


def _dscg_run(rows: Iterable[Any]) -> list[Any]:
    """Return the longest consecutive-bind run of square indicator targets."""
    ordered = sorted((row for row in rows if _eligible(row)), key=lambda r: r.first_bind)
    if not ordered:
        return []
    runs: list[list[Any]] = [[ordered[0]]]
    for row in ordered[1:]:
        if row.first_bind - runs[-1][-1].first_bind <= 1:
            runs[-1].append(row)
        else:
            runs.append([row])
    best = max(runs, key=len)
    return best if len(best) >= _MIN_CLUSTER else ordered


def candidates(rows: Iterable[Any]) -> list[int]:
    """Rank DSCG targets with the rear-seat copy (highest bind) first."""
    run = _dscg_run(rows)
    run.sort(key=lambda row: row.first_bind, reverse=True)
    return [row.id for row in run]


def inspect(image: Any) -> tuple[bool, bool]:
    """Classify a frame as ``(acceptable, blank)``.

    The RWR targets are the same size but draw inside a small central circle,
    so a wide horizontal extent identifies a radar page.  Thin scope lines are
    missed by strided sampling, hence whole sampled rows are scanned instead.
    """
    if image.width != _RADAR_SIZE or image.height != _RADAR_SIZE:
        return False, False
    bgra = image.bgra
    stride = image.width * 4
    first = image.width
    last = -1
    for y in range(0, image.height, _ROW_STEP):
        row = bgra[y * stride : (y + 1) * stride]
        for channel in (0, 1, 2):
            column = row[channel::4].translate(_MASK)
            low = column.find(b"\x01")
            if low < 0:
                continue
            high = column.rfind(b"\x01")
            if low < first:
                first = low
            if high > last:
                last = high
    if last < 0:
        return True, True
    return last - first >= _MIN_EXTENT, False


class _Selector:
    """Sticky view selection shared between the capture worker and validator.

    ``candidates`` ranks the view ids for a catalog snapshot and ``classify``
    maps a frame to ``(acceptable, blank)``.  Both default to the DSCG rules;
    the RWR adapter (``aircraft.f4e.rwr``) reuses this class with its own pair.
    """

    def __init__(self, candidates: Any = None, classify: Any = None) -> None:
        self._candidates = candidates or globals()["candidates"]
        self._classify = classify or inspect
        self.current: int | None = None
        self.preferred: int | None = None
        self.tried: set[int] = set()
        self.failing_since = 0.0

    def reset(self) -> None:
        """Forget everything after the producer disconnects or changes PID."""
        self.current = None
        self.preferred = None
        self.tried.clear()
        self.failing_since = 0.0

    def __call__(self, rows: Iterable[Any]) -> int | None:
        order = self._candidates(rows)
        if not order:
            self.current = None
            self.preferred = None
            return None
        self.tried.intersection_update(order)
        preferred = order[0]
        if preferred != self.preferred:
            self.preferred = preferred
            self.failing_since = 0.0
        if self.current not in order:
            self.current = None
        if self.current is not None and self.current not in self.tried:
            return self.current
        for view_id in order:
            if view_id not in self.tried:
                self.current = view_id
                self.failing_since = 0.0
                return view_id
        self.tried.clear()
        self.current = preferred
        self.failing_since = 0.0
        return self.current

    def validate(self, image: Any) -> bool:
        ok, blank = self._classify(image)
        if ok and blank and self.current != self.preferred:
            ok = False
        if ok:
            self.failing_since = 0.0
            return True
        now = time.monotonic()
        if self.current == self.preferred:
            if not self.failing_since:
                self.failing_since = now
            if now - self.failing_since < _GRACE_S:
                return False
        if self.current is not None:
            self.tried.add(self.current)
        self.current = None
        self.failing_since = 0.0
        return False


class DscgCapture:
    """One shared subscription to the WSO DSCG render target."""

    def __init__(self, service: Any | None = None) -> None:
        if service is None:
            from backend.reshade import capture as service
        self._selector = _Selector()
        self._subscription = service.subscribe(self._selector, self._selector.validate)

    def latest(self) -> tuple[str, Any | None]:
        """Return ``(status, Image | None)`` for the newest accepted frame."""
        status, image = self._subscription.latest()
        if status == "offline":
            self._selector.reset()
        return status, image

    def close(self) -> None:
        """Release the capture slot and stop the producer when idle."""
        self._subscription.close()
