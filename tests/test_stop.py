"""Stop should resolve the active VM and reject a mistyped name."""

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "src/winlix.py"
spec = importlib.util.spec_from_file_location("winlix_stop", SOURCE)
winlix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(winlix)


class StopTests(unittest.TestCase):
    def test_mistyped_vm_name_suggests_existing_vm(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)):
            (Path(temporary) / "vms/pronto-windows").mkdir(parents=True)
            with self.assertRaisesRegex(winlix.WinlixError, "pronto-windows"):
                winlix.stop_vm("windows-pronto", False, 1)

    def test_stop_without_name_selects_single_active_vm(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)):
            folder = Path(temporary) / "vms/pronto-windows"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"disk")
            with patch.object(winlix, "qmp", side_effect=lambda name, _: {"status": "running"}
                              if name == "pronto-windows" else None), patch.object(
                winlix, "stop_vm"
            ) as stop, patch.object(sys, "argv", ["winlix", "stop"]), contextlib.redirect_stdout(io.StringIO()):
                winlix.main()
            stop.assert_called_once_with("pronto-windows", False, 60)

    def test_restart_stops_then_starts_same_vm(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)), patch.object(
            winlix, "USER_CONFIG", Path(temporary) / "config"
        ), patch.object(winlix, "CONFIG", Path(temporary) / "system"):
            folder = Path(temporary) / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"disk")
            order = []
            with patch.object(winlix, "stop_vm", side_effect=lambda *args: order.append(("stop", args))), patch.object(
                winlix, "launch", side_effect=lambda *args, **kwargs: order.append(("start", args[0]))
            ), patch.object(sys, "argv", ["winlix", "restart", "demo"]):
                winlix.main()
            self.assertEqual(order, [("stop", ("demo", False, 60)), ("start", "demo")])


if __name__ == "__main__":
    unittest.main()
