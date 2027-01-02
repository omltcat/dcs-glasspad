"""Isolated filesystem tests. No DCS install or native binary required."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import reshade_manager as m
from backend.dcs_manager import prepare_reshade


class Ownership(unittest.TestCase):
    def setUp(self):
        """Create a fresh fake bin tree with a test-only host hash."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "bin"
        self.folder.mkdir()
        (self.folder / "DCS.exe").touch()
        (self.root / m.ADD).write_bytes(b"test plugin")
        (self.root / m.DLL).write_bytes(b"fixture host")
        self.enterContext(patch.object(m, "PAYLOAD", self.root))
        self.enterContext(
            patch.dict(m.HASH, {m.DLL: hashlib.sha256(b"fixture host").hexdigest()})
        )
        self.enterContext(patch.object(m, "is_dcs_running", return_value=False))

    def apply(self, install=True):
        """Exercise the same preview and deferred action as the desktop window.

        Args:
            install: Select installation or receipt-based removal.

        Returns:
            Log messages from the completed operation.
        """
        return prepare_reshade(self.root, install)[1]()

    def test_private(self):
        self.apply()
        self.assertTrue((self.folder / m.DLL).exists())
        self.apply(False)
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "DCS.exe"])

    def test_existing(self):
        (self.folder / "d3d11.dll").write_bytes(b"fixture host")
        ini = self.folder / m.INI
        config = b"[ADDON]\nAddonPath=mine\n"
        ini.write_bytes(config)
        dest = self.folder / "mine"
        dest.mkdir()
        self.apply()
        self.assertTrue((dest / m.ADD).exists())
        self.apply(False)
        self.assertEqual(ini.read_bytes(), config)
        self.assertTrue((self.folder / "d3d11.dll").exists())
        self.assertFalse((dest / m.ADD).exists())

    def test_other_plugin(self):
        self.apply()
        other = self.folder / "new.addon64"
        other.touch()
        self.apply(False)
        self.assertTrue(other.exists() and (self.folder / m.DLL).exists())
        self.assertFalse((self.folder / m.ADD).exists())

    def test_customized(self):
        self.apply()
        (self.folder / m.INI).write_bytes(b"[GENERAL]")
        self.apply(False)
        self.assertTrue((self.folder / m.DLL).exists())
        self.assertEqual((self.folder / m.INI).read_bytes(), b"[GENERAL]")

    def test_conflict(self):
        (self.folder / m.DLL).write_bytes(b"unknown")
        self.assertRaises(ValueError, self.apply)
        self.assertFalse((self.folder / m.MARK).exists())

    def test_external_path(self):
        (self.folder / m.INI).write_text("[ADDON]\nAddonPath=..")
        self.assertRaises(ValueError, self.apply)

    def test_replaced(self):
        self.apply()
        (self.folder / m.ADD).write_bytes(b"replacement")
        self.assertRaises(ValueError, self.apply, False)
        self.assertTrue((self.folder / m.MARK).exists())

    def test_rollback(self):
        create = m.create

        def fail(path, data):
            if path.name == m.DLL:
                raise PermissionError()
            create(path, data)

        # Test rollback directly without triggering a real administrator prompt.
        with patch.object(m, "create", fail):
            self.assertRaises(PermissionError, m.manage, self.folder, "install")
        self.assertEqual(list(self.folder.iterdir()), [self.folder / "DCS.exe"])

    def test_change_after_confirmation(self):
        self.apply()
        action = prepare_reshade(self.root, False)[1]
        (self.folder / "custom.ini").touch()
        self.assertRaises(ValueError, action)
        self.assertTrue((self.folder / m.DLL).exists())

    def test_both_binary_directories(self):
        """Explicit install choice and receipt-based removal stay in one bin."""
        other = self.root / "bin-mt"
        other.mkdir()
        (other / "DCS.exe").touch()
        preview, work = prepare_reshade(self.root, True, binary="bin-mt")
        self.assertIn(str(other / m.ADD), preview)
        work()
        self.assertFalse((self.folder / m.ADD).exists())
        self.apply(False)
        self.assertFalse((other / m.ADD).exists())

    def test_custom_runtime(self):
        """Recognized non-pinned hosts get a warning and stay byte-identical."""
        host = self.folder / m.DLL
        host.write_bytes(b"existing build")
        with patch.object(m, "runtime_version", return_value="6.x"):
            preview, work = prepare_reshade(self.root, True)
            self.assertIn("unverified", preview)
            self.assertNotIn(str(host), preview)
            work()
        self.apply(False)
        self.assertEqual(host.read_bytes(), b"existing build")

    def test_runtime_changed(self):
        """An unverified host cannot be swapped after the confirmation."""
        host = self.folder / m.DLL
        host.write_bytes(b"existing build")
        with patch.object(m, "runtime_version", return_value="6.x"):
            preview, work = prepare_reshade(self.root, True, lang="zh")
            self.assertIn("尚未验证", preview)
            host.write_bytes(b"replacement")
            self.assertRaises(ValueError, work)
        self.assertFalse((self.folder / m.MARK).exists())

    def test_uac_roundtrip(self):
        """Simulate access denial and run the exact child entry point unelevated."""
        import shlex

        import run_server

        original = m.manage

        def child(flag, args):
            with patch.object(m, "manage", original):
                self.assertEqual(
                    run_server.main(
                        [flag, *[x.strip('"') for x in shlex.split(args, posix=False)]]
                    ),
                    0,
                )

        with (
            patch.object(m, "manage", side_effect=PermissionError),
            patch(
                "backend.vdd_manager.run_elevated_helper", side_effect=child
            ) as elevate,
        ):
            self.apply()
            self.apply(False)
            self.assertEqual(elevate.call_count, 2)
        self.assertFalse((self.folder / m.MARK).exists())

    def test_uac_cancelled(self):
        """Cancellation must not create files or report success."""
        with (
            patch.object(m, "manage", side_effect=PermissionError),
            patch(
                "backend.vdd_manager.run_elevated_helper", side_effect=PermissionError
            ),
            self.assertRaisesRegex(PermissionError, "管理员"),
        ):
            prepare_reshade(self.root, True, lang="zh")[1]()
        self.assertFalse((self.folder / m.MARK).exists())

    def test_wrong_confirmation(self):
        """The elevated path must recompute and match the approved plan."""
        from backend.dcs_manager import apply_elevated_reshade

        self.assertRaises(
            ValueError, apply_elevated_reshade, self.folder, "install", "bad"
        )
        self.assertFalse((self.folder / m.MARK).exists())
