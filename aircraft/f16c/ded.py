"""Map DCS indication labels onto the 25 x 5 DED grid."""

_GLYPHS = str.maketrans({"o": "°", "a": "↕", "u": "↑", "d": "↓"})


def position_fields(entries, pages):
    if not entries or not pages:
        return []
    names = {entry["name"].removesuffix("_inv") for entry in entries}
    best = max(pages, key=lambda p: len(names.intersection(p)))
    cells = []
    for item in entries:
        name = item["name"].removesuffix("_inv")
        pos = best.get(name)
        if pos is None:
            # Separate common layers can appear with any subpage. Don't guess
            # if a reused name has multiple possible screen positions.
            candidates = {tuple(p[name]) for p in pages if name in p}
            if len(candidates) != 1:
                continue
            pos = candidates.pop()
        x, y, inverse = pos
        value = item["val"].translate(_GLYPHS)
        cells.append([x, y, value, inverse or item["name"].endswith("_inv")])
    return cells
