"""Verifies the SPICE launch path without starting a Windows VM."""

import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "src/winlix.py"
spec = importlib.util.spec_from_file_location("winlix_display", SOURCE)
winlix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(winlix)


class DisplayTests(unittest.TestCase):
    def test_spice_uses_spice_app_and_requires_viewer(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "winlix"
            folder = data / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            with patch.object(winlix, "USER_CONFIG", Path(temporary) / "config"), patch.object(
                winlix, "CONFIG", Path(temporary) / "system"
            ):
                config = winlix.read_config("demo", {"display": "spice", "acceleration": "tcg",
                                                       "usb_devices": []})
            class Process:
                pid = 123

                def poll(self):
                    return None

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": temporary}), patch.object(
                winlix, "DATA", data
            ), patch.object(
                winlix, "qmp", side_effect=[None, {"running": True}]
            ), patch.object(winlix.shutil, "which", return_value="/usr/bin/remote-viewer"), patch.object(
                winlix.subprocess, "Popen", return_value=Process()
            ) as launch, contextlib.redirect_stdout(io.StringIO()):
                winlix.launch("demo", config, None)
            arguments = launch.call_args.args[0]
            self.assertEqual(arguments[arguments.index("-display") + 1], "spice-app")
            self.assertEqual(arguments[arguments.index("-vga") + 1], "qxl")
            self.assertIn("spicevmc,id=vdagent,name=vdagent", arguments)


if __name__ == "__main__":
    unittest.main()
