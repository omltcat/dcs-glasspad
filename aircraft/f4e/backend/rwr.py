"""ReShade DX11 capture adapter for the F-4E radar warning receiver indicator.

DCS paints the AN/ALR-46 dynamic symbol layer ("ccALR46" indicator page,
``Cockpit/Scripts/RWR/indicator/alr46_page.lua``) into its own 1024 x 1024
``R11G11B10_FLOAT`` render target, separate from the five DSCG pages:

* the dynamic layer holds the contacts (up to 16), the priority diamond, the
  launch circle, the four noise bars around the centre and the bearing/file
  read-outs near the bottom;
* the static dial face (tick ring, inner ring, centre ring, crosshair) is part
  of the cockpit model texture and never appears in this target.  The browser
  overlay draws that face itself (``.rwr-reticle`` in the F-4E skin) using the
  radii measured against the live ALR-46 screen in the cockpit.
* the two RWR targets bind right after the radar pages (pilot copy first,
  rear-seat / WSO copy last), so the rear-seat copy is preferred and the
  pilot copy is the sticky fallback;
* the page coordinate space maps ``[-1, 1]`` onto the full 1024 x 1024 target
  (centre 512, 512): the noise bars run r = 0.1 .. 0.2 (52 .. 104 px), the
  bearing read-out sits at y = -0.87 (below the centre), the diamond contact
  radii are normalised to the same unit.  The whole target is streamed so the
  overlay can scale it onto the drawn dial 1 : 1.

Identification is the same evidence trail as :mod:`aircraft.f4e.dscg`: the
catalog was probed against the live F-4E cockpit, the RWR symbols stay inside
a narrow azimuth band, and the DSCG selector's wide-span rule rejects exactly
these views, which is why they are excluded here and the polarity of the rule
is inverted.
"""

from __future__ import annotations

from typing import Any, Iterable

from aircraft.f4e.backend import dscg

#: Symbol-layer target size; the page coordinate space [-1, 1] spans it all.
_RWR_SIZE = 1024


def candidates(rows: Iterable[Any]) -> list[int]:
    """Rank RWR targets (rear-seat copy, highest bind, first)."""
    rows = list(rows)
    radar = set(dscg.candidates(rows))
    order = [
        row
        for row in rows
        if row.id not in radar and dscg._eligible(row)
    ]
    order.sort(key=lambda row: row.first_bind, reverse=True)
    return [row.id for row in order]


def inspect(image: Any) -> tuple[bool, bool]:
    """Classify a frame as ``(acceptable, blank)`` for the RWR selector.

    The symbol layer spans well under 400 px horizontally; a wide picture
    would be a radar page and is rejected so a mis-ranked target can never be
    shown.
    """
    wide, blank = dscg.inspect(image)
    if blank:
        return True, True
    return not wide, False


class RwrCapture:
    """One shared subscription to the WSO RWR symbol target, full frame."""

    def __init__(self, service: Any | None = None) -> None:
        if service is None:
            from backend.reshade import capture as service
        self._selector = dscg._Selector(candidates=candidates, classify=inspect)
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
