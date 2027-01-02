"""F-16C adapter for the optional shared RWR capture provider."""

import json
import math
from pathlib import Path
import struct

CONFIG = json.loads((Path(__file__).parent / "data/rwr.json").read_text("utf8"))


def decode_label(key):
    """Read the F-16 font in draw order. Unknown cells invalidate the whole label."""
    role, _, cells = key.partition("/")
    if role != "text":
        return None
    alphabet = CONFIG["characters"]
    indices = cells.split(",")
    if not all(i.isdecimal() and int(i) < len(alphabet) for i in indices):
        return None
    return "".join(alphabet[int(i)] for i in indices).strip() or None


def profile(bin_dir):
    """Build once per installation from local cockpit assets, outside the frame loop."""
    from backend.rwr import Profile, alpha_signature
    from backend.rwr_geometry import sheet

    root = Path(bin_dir).parent / "Mods/aircraft/F-16C/Cockpit/IndicationResources/RWR"
    opts = CONFIG["profile"]
    size = opts["width"], opts["height"]
    sheets = tuple(
        (role, alpha_signature(sheet(root / name, *size), *size))
        for role, name in CONFIG["sheets"].items()
    )
    return Profile(sheets=sheets, **opts)


def capture(pid, selection):
    """Return a snapshot and draw count so hosts can back off on transport gaps."""
    from backend.rwr import sample

    report = sample(pid, selection)
    return decode(report), len(report["geometry"])


class Snapshot(list):
    """A valid empty snapshot represents a blink, unlike an incomplete sample."""

    def __init__(self):
        super().__init__()
        self.overlays = []


def decode(report):
    """Map projected live draws to scope symbols. Reject partial or instanced frames."""
    from backend.rwr_geometry import project, quad_centers

    draws = report["geometry"]
    if (not 4 <= len(draws) <= 64 or report.get("skipped")
            or report.get("recorded", len(draws)) != len(draws)
            or any(d["instances"] != 1 for d in draws)):
        return None
    try:
        points = project(draws, CONFIG)
    except (ValueError, struct.error):
        return None

    result = Snapshot()
    marks = [(x, y) for key, x, y in points if key == "marks/8"]
    carets = [(x, y) for key, x, y in points if key == "marks/4"]
    for draw, (key, x, y) in zip(draws, points):
        radius = math.hypot(x, y)
        # The indication atlas uses uneven regions. Keep each outline at its
        # own projected position even when several labels share a bearing.
        if key.startswith("marks/") and len(draw["order"]) == 6 and radius <= 115:
            u, v = next(quad_centers(draw, CONFIG))
            for kind, (a, b) in CONFIG["outlines"].items():
                if abs(u - a) < .045 and abs(v - b) < .045:
                    result.overlays.append(dict(kind=kind, x=x, y=y))
                    break
        code = decode_label(key)
        if not code or not .275 < radius < 115.5:
            continue
        # Shared coordinates increase downwards. The panel uses clockwise
        # radians from twelve o'clock and positive upward caret offsets.
        caret = next((y - b for a, b in carets
                      if abs(a - x) < .165 and 5.5 < y - b < 15.125), None)
        result.append(dict(code=code, az=math.atan2(x, -y), radius=radius,
                           caret=caret, primary=any(
                               math.hypot(a - x, b - y) < .275 for a, b in marks)))
    return result


def needs_geometry(state):
    """Use live cockpit state for both mission types, independent of Tacview."""
    return state.get("rwrSource") in ("hmd", "empty", "unavailable")


def apply(state,tracks):
    """Use the visible instrument snapshot even when the helmet has no bearing."""
    if not needs_geometry(state) or not isinstance(tracks,Snapshot):return
    labels=state.get('rwr') or []
    left=list(labels.values() if isinstance(labels,dict) else labels)
    chosen=[]
    for track in sorted(tracks,key=lambda t:not t['primary']):
        if track['code'] in left:
            left.remove(track['code'])
            chosen.append(track)
    # Never make a helmet primary reappear in the off phase of a drawn alert.
    state['rwrOverlays']=tracks.overlays
    state['contacts']=chosen
    state['rwrGeometry']=True
