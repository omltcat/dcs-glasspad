"""Convenience launcher for the F-16C DED font builder.

The actual (stdlib-only) implementation lives in ``aircraft/f16c/dedfont.py``,
which is also used by the backend to generate the font automatically at startup.
Run this script directly if you want to rebuild the font manually::

    python aircraft/f16c/tools/build_ded_font.py
    python aircraft/f16c/tools/build_ded_font.py --atlas "D:\\DCS World"

Requires no third-party packages; ``--help`` lists all options.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running the tool from any working directory in a source checkout.
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from aircraft.f16c.dedfont import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
