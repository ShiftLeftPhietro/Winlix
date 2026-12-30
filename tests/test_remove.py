"""Protege a remoção completa contra resíduos e nomes parecidos."""

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "src/winlix.py"
spec = importlib.util.spec_from_file_location("winlix_tested", SOURCE)
winlix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(winlix)


class RemoveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "data/winlix"
        self.config = self.root / "config/winlix"
        self.runtime = self.root / "runtime"
        self.runtime.mkdir()
        self.addCleanup(patch.stopall)
        patch.object(winlix, "DATA", self.data).start()
        patch.object(winlix, "USER_CONFIG", self.config).start()
        patch.object(winlix, "qmp", return_value=None).start()
        patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.runtime)}).start()

    def fixture(self):
        vm = self.data / "vms/demo"
        (vm / "shared").mkdir(parents=True)
        (vm / "windows.qcow2").write_bytes(b"disk")
        (vm / "qemu.log").write_text("old log")
        (vm / "shared/file.txt").write_text("tool")
        (self.config / "vms").mkdir(parents=True)
        (self.config / "vms/demo.toml").write_text("cpus = 2\n")
        (self.data / "aliases").mkdir()
        (self.data / "aliases/alias").symlink_to("demo")
        (self.runtime / "winlix").mkdir()
        (self.runtime / "winlix/demo.sock").touch()
        return vm

    def remove(self, selector="demo", delete=True):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            winlix.remove_vm(selector, delete)
        return output.getvalue()

    def test_delete_clears_current_and_old_archives_without_touching_other_vm(self):
        vm = self.fixture()
        old = self.data / "removed/demo-abcdefgh"
        old.mkdir(parents=True)
        (old / "windows.qcow2").write_bytes(b"old disk")
        other = self.data / "removed/demo-extra-abcdefgh"
        other.mkdir()
        (other / "windows.qcow2").write_bytes(b"other disk")
        self.remove("alias")
        self.assertFalse(vm.exists())
        self.assertFalse(old.exists())
        self.assertTrue(other.exists())
        self.assertFalse((self.data / "aliases/alias").exists())
        self.assertFalse((self.config / "vms/demo.toml").exists())
        self.assertFalse((self.runtime / "winlix/demo.sock").exists())
        self.assertFalse((self.data / "locks/demo.lock").exists())

    def test_keep_volume_retains_only_disk_and_later_delete_purges_it(self):
        vm = self.fixture()
        output = self.remove(delete=False)
        self.assertFalse(vm.exists())
        kept = Path(output.split("Volume mantido: ", 1)[1].strip())
        self.assertEqual(kept.read_bytes(), b"disk")
        self.assertEqual([path.name for path in kept.parent.iterdir()], ["windows.qcow2"])
        self.remove()
        self.assertFalse(kept.parent.exists())

    def test_running_vm_is_not_removed(self):
        vm = self.fixture()
        with patch.object(winlix, "qmp", return_value={"status": "running"}):
            with self.assertRaisesRegex(winlix.WinlixError, "Desligue"):
                self.remove()
        self.assertTrue((vm / "windows.qcow2").exists())
        self.assertTrue((self.config / "vms/demo.toml").exists())

    def test_cli_remove_without_flag_deletes_everything(self):
        vm = self.fixture()
        env = {**os.environ, "XDG_DATA_HOME": str(self.root / "data"),
               "XDG_CONFIG_HOME": str(self.root / "config"),
               "XDG_RUNTIME_DIR": str(self.runtime)}
        result = subprocess.run([str(SOURCE.parents[1] / "bin/winlix"), "remove", "demo"],
                                env=env, text=True, capture_output=True, check=True)
        self.assertIn("VM removida: demo", result.stdout)
        self.assertFalse(vm.exists())
        self.assertFalse((self.config / "vms/demo.toml").exists())

    def test_preview_and_cleanup_scan_are_read_only(self):
        vm = self.fixture()
        old = self.data / "removed/demo-abcdefgh"
        old.mkdir(parents=True)
        (old / "windows.qcow2").write_bytes(b"old")
        with contextlib.redirect_stdout(io.StringIO()) as output:
            winlix.preview_remove("demo", True)
            winlix.scan_cleanup()
        self.assertIn(str(vm), output.getvalue())
        self.assertIn(str(old), output.getvalue())
        self.assertTrue((vm / "windows.qcow2").exists())
        self.assertTrue((old / "windows.qcow2").exists())

    def test_network_setting_preserves_other_vm_options(self):
        self.fixture()
        path = self.config / "vms/demo.toml"
        with contextlib.redirect_stdout(io.StringIO()):
            winlix.set_vm_network("demo", False)
            winlix.set_vm_network("demo", True)
            winlix.set_vm_setting("demo", "display", '"spice"')
        self.assertEqual(path.read_text(), "cpus = 2\nnetwork = true\ndisplay = \"spice\"\n")


if __name__ == "__main__":
    unittest.main()
