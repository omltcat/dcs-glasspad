"""Regression checks for configurable symbol profiles."""

import unittest

from backend.rwr import Profile, alpha_signature


class ProfileTests(unittest.TestCase):
    def test_rectangular_grid(self):
        alpha = bytes(range(64))
        self.assertEqual(alpha_signature(alpha, 8, 8), alpha)
        self.assertEqual(
            alpha_signature(bytes([204]) * 256 * 128, 256, 128), bytes([204]) * 64
        )

    def test_reject_missing_data(self):
        with self.assertRaises(ValueError):
            alpha_signature(b"", 256, 128)
        with self.assertRaises(ValueError):
            Profile((("text", bytes(64)),))

    def test_discovery_and_bounds(self):
        self.assertEqual(Profile().sheets, ())
        with self.assertRaises(ValueError):
            Profile(multiple=0)
        with self.assertRaises(ValueError):
            Profile(max_vertices=2049)
