"""Regression checks for reticle-relative symbol placement."""

import json
from pathlib import Path
import struct
import unittest
import xml.etree.ElementTree as ET
from backend.rwr_preview import project, render


def quad(cell, x, y, role="marks"):
    """Generate one synthetic glyph with camera translation and known UVs."""
    matrix = [0.0] * 16
    matrix[2] = matrix[5] = 1
    matrix[3] = 1 + x / 2750
    matrix[7] = 2 + y / 2750
    vertices = b"".join(
        struct.pack("<12x2f", (cell % 7 + u) / 7, (cell // 7 + v) / 7)
        for u, v in ((0.1, 0.1), (0.9, 0.1), (0.9, 0.9), (0.1, 0.9))
    )
    return dict(
        sheet=role,
        stride=20,
        topology=4,
        order=[0, 1, 2, 0, 2, 3],
        vertices=vertices.hex(),
        constants=struct.pack("<16f", *matrix).hex(),
    )


class PreviewTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / "docs/rwr-example.json"
        self.cfg = json.loads(path.read_text("utf8"))
        self.arms = [
            quad(18, x, y)
            for x, y in ((17.38, 0), (-17.38, 0), (0, 17.38), (0, -17.38))
        ]

    def test_duplicate_symbols_and_orientation(self):
        points = project([quad(4, 30, 40), quad(4, -30, -40), *self.arms], self.cfg)
        self.assertEqual(len(points), 2)
        self.assertAlmostEqual(points[0][1], 30, places=2)
        self.assertAlmostEqual(points[0][2], -40, places=2)
        self.assertEqual(
            len(
                ET.fromstring(render(points, self.cfg["labels"])).findall(
                    ".//{*}g[@transform]"
                )
            ),
            2,
        )

    def test_bad_reticle(self):
        with self.assertRaises(ValueError):
            project(self.arms[:-1], self.cfg)
        with self.assertRaises(ValueError):
            project([quad(18, 0, 0), *self.arms[1:]], self.cfg)
