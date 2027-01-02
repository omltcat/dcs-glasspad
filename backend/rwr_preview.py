"""Local material discovery and offline instrument calibration."""

import argparse
import html
import json
import struct
from pathlib import Path


from .rwr_geometry import project, sheet


def render(points, labels):
    """Render one local SVG scope, keeping unrecognized cell IDs visible."""
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-125 -125 250 250" width="750" height="750">',
        '<rect x="-125" y="-125" width="250" height="250" fill="#061009"/>',
        '<g fill="none" stroke="#79ba67" stroke-width=".6"><circle r="100"/><circle r="50"/><path d="M-100 0H100M0 -100V100"/></g>',
    ]
    shapes = {
        "diamond": '<path d="M0 -14L14 0L0 14L-14 0Z"/>',
        "square": '<rect x="-7" y="-7" width="14" height="14"/>',
        "circle": '<circle r="9.9"/>',
        "caret": '<path d="M-4 -8L0 -10L4 -8"/>',
    }
    for key, x, y in points:
        label = labels.get(key, key)
        symbol = (
            shapes.get(label)
            or f'<text fill="#9aff68" stroke="none" font-size="8" text-anchor="middle" y="3">{html.escape(label)}</text>'
        )
        parts.append(
            f'<g transform="translate({x:.3f} {y:.3f})" fill="none" stroke="#9aff68">{symbol}</g>'
        )
    return "".join(parts) + "</svg>"


def main():
    """Collect local metadata, save one matched frame or replay a JSON frame."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("discover", "capture", "preview"))
    parser.add_argument("--pid", type=int)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--frame", type=Path, default=Path("frame.json"))
    parser.add_argument("--svg", type=Path, default=Path("scope.svg"))
    args = parser.parse_args()
    cfg = json.loads(args.config.read_text("utf-8-sig")) if args.config else {}
    if args.action == "preview":
        frame = json.loads(args.frame.read_text("utf-8"))
        if frame["skipped"] or frame["dropped"] or frame["pending"]:
            parser.error("Incomplete frame. Narrow the filters and retry.")
        points = project(frame["geometry"], cfg)
        args.svg.write_text(render(points, cfg.get("labels", {})), "utf8")
        print(json.dumps(points))
        return
    if not args.pid:
        parser.error("Provide --pid for live sampling")
    from .rwr import Profile, alpha_signature, sample

    options = cfg.get("profile", {})
    refs = []
    if args.action == "capture":
        width, height = options.get("width", 512), options.get("height", 512)
        for role, name in cfg["sheets"].items():
            refs.append(
                (
                    role,
                    alpha_signature(
                        sheet(args.root / name, width, height), width, height
                    ),
                )
            )
        if not refs:
            parser.error("Provide at least one sheet")
    report = sample(
        args.pid, Profile(tuple(refs), filter_discovery=bool(options), **options)
    )
    args.frame.write_text(json.dumps(report, default=bytes.hex, indent=2), "utf8")
    print({k: v for k, v in report.items() if isinstance(v, int)})
    print("Draw records", len(report["geometry"]))
    for row in sorted(report["candidates"], key=lambda r: -r["hits"]):
        print(*row.values())


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        RuntimeError,
        KeyError,
        ValueError,
        struct.error,
        IndexError,
    ) as error:
        raise SystemExit(str(error)) from error
