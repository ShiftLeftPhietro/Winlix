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
    def test_rdp_viewer_waits_through_a_long_windows_update(self):
        with patch.object(winlix, "read_config", return_value={"rdp_port": 43415,
                                                               "fullscreen": True}), patch.object(
            winlix, "qmp", return_value={"running": True}
        ), patch.object(winlix, "rdp_ready", side_effect=[False] * 91 + [True]), patch.object(
            winlix.time, "sleep"
        ), patch.object(winlix, "run_rdp") as viewer:
            winlix.rdp_viewer_worker("demo")
        viewer.assert_called_once()

    def test_rdp_viewer_reconnects_after_windows_reboots(self):
        with patch.object(winlix, "read_config", return_value={"rdp_port": 43415,
                                                               "fullscreen": True}), patch.object(
            winlix, "qmp", return_value={"running": True}
        ), patch.object(winlix, "rdp_ready", side_effect=[True, False, True]), patch.object(
            winlix.time, "sleep"
        ), patch.object(winlix, "run_rdp", side_effect=[
            winlix.subprocess.CalledProcessError(1, "xfreerdp"), None,
        ]) as viewer, contextlib.redirect_stdout(io.StringIO()):
            winlix.rdp_viewer_worker("demo")
        self.assertEqual(viewer.call_count, 2)

    def test_rdp_mode_starts_vm_headless_and_opens_viewer(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "winlix"
            folder = data / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            with patch.object(winlix, "USER_CONFIG", Path(temporary) / "config"), patch.object(
                winlix, "CONFIG", Path(temporary) / "system"
            ):
                config = winlix.read_config("demo", {"display": "rdp", "fullscreen": True,
                                                       "acceleration": "tcg", "usb_devices": []})

            class Process:
                pid = 123

                def poll(self):
                    return None

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": temporary}), patch.object(
                winlix, "DATA", data
            ), patch.object(winlix, "qmp", side_effect=[None, {"running": True}]), patch.object(
                winlix.shutil, "which", return_value="/usr/bin/xfreerdp"
            ), patch.object(winlix.subprocess, "Popen", return_value=Process()) as launch, patch.object(
                winlix, "open_rdp_viewer"
            ) as viewer, contextlib.redirect_stdout(io.StringIO()):
                winlix.launch("demo", config, None)
            arguments = launch.call_args.args[0]
            self.assertEqual(arguments[arguments.index("-display") + 1], "none")
            self.assertIn("-:3389", arguments[arguments.index("-nic") + 1])
            viewer.assert_called_once_with("demo", folder)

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
            self.assertEqual(arguments[arguments.index("-vga") + 1], "std")
            self.assertNotIn("qxl-vga,vgamem_mb=64,ram_size_mb=128,vram_size_mb=64", arguments)
            self.assertIn("spicevmc,id=vdagent,name=vdagent", arguments)

    def test_fullscreen_spice_uses_private_socket_and_viewer(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary) / "winlix"
            folder = data / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            with patch.object(winlix, "USER_CONFIG", Path(temporary) / "config"), patch.object(
                winlix, "CONFIG", Path(temporary) / "system"
            ):
                config = winlix.read_config("demo", {"display": "spice", "video": "qxl", "fullscreen": True,
                                                       "acceleration": "tcg", "usb_devices": []})
            class Process:
                pid = 123

                def poll(self):
                    return None

            with patch.dict(os.environ, {"XDG_RUNTIME_DIR": temporary}), patch.object(
                winlix, "DATA", data
            ), patch.object(winlix, "qmp", side_effect=[None, {"running": True}]), patch.object(
                winlix.shutil, "which", return_value="/usr/bin/remote-viewer"
            ), patch.object(winlix.subprocess, "Popen", return_value=Process()) as launches, patch.object(
                winlix.time, "sleep"
            ), contextlib.redirect_stdout(io.StringIO()):
                winlix.launch("demo", config, None)
            qemu = launches.call_args_list[0].args[0]
            viewer = launches.call_args_list[1].args[0]
            self.assertEqual(qemu[qemu.index("-display") + 1], "none")
            self.assertIn("-spice", qemu)
            self.assertIn("unix=on,addr=", qemu[qemu.index("-spice") + 1])
            self.assertIn("hostfwd=tcp:127.0.0.1:", qemu[qemu.index("-nic") + 1])
            self.assertIn("-:3389", qemu[qemu.index("-nic") + 1])
            self.assertEqual(viewer[:3], ["remote-viewer", "--full-screen", "--auto-resize=always"])
            self.assertTrue(viewer[3].startswith("spice+unix:///"))


if __name__ == "__main__":
    unittest.main()
