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
  (pilot symbology first, WSO last) while the two RWR targets sit later in the
  frame.  Candidates are taken from the longest run of consecutive bind
  positions, so the RWR pair is never probed.
* Inside that run the rear-seat copy binds last (the front-seat copy binds
  earlier).  Switching the WSO ``screen_mode`` selector to OFF blanks only the
  rear-seat target; the front-seat copy keeps drawing.
* RWR targets draw inside a ~200 px circle while a radar page spans the full
  width, and an idle (OFF/TV) page is fully black.  Frames narrower than
  400 px are rejected so a mis-ranked RWR target can never replace the DSCG
  picture.

View retry and stickiness belong to the shared capture service: the aircraft
binding is a plain :class:`backend.aircraft_base.ReShadeChannel` carrying this
module's ``candidates`` ranking and ``validate`` frame check.
"""

from __future__ import annotations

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


def validate(image: Any) -> bool:
    """Accept a radar page or a blank page; reject narrow symbol layers.

    A blank frame is a powered-off or TV page: the WSO DSCG target goes dark
    whenever ``screen_mode`` is set to OFF or TV, so blank frames must stay
    acceptable.  A narrow frame is the RWR scope and is rejected so a
    mis-ranked candidate can never replace the radar picture.
    """
    wide, blank = inspect(image)
    return wide or blank
