"""SSH forwarding and remote PowerShell commands."""

import base64
import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "src/winlix.py"
spec = importlib.util.spec_from_file_location("winlix_remote", SOURCE)
winlix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(winlix)


class RemoteTests(unittest.TestCase):
    def test_prepare_ssh_stages_admin_scripts(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)):
            folder = Path(temporary) / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            with contextlib.redirect_stdout(io.StringIO()):
                winlix.prepare_ssh("demo")
            self.assertTrue((folder / "shared/Winlix-Enable-SSH.ps1").is_file())
            self.assertTrue((folder / "shared/Winlix-Enable-SSH.cmd").is_file())

    def test_exec_encodes_powershell_without_shell_interpolation(self):
        command = "Write-Output 'Olá; $HOME'"
        with patch.object(winlix, "ssh_arguments", return_value=["ssh", "user@127.0.0.1"]), patch.object(
            winlix.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ) as execute:
            winlix.run_ssh("demo", {}, command=command)
        encoded = execute.call_args.args[0][-1].split("-EncodedCommand ", 1)[1]
        self.assertEqual(base64.b64decode(encoded).decode("utf-16le"), command)

    def test_port_is_stable_and_per_vm(self):
        config = {"ssh_port": 0}
        self.assertEqual(winlix.ssh_port("demo", config), winlix.ssh_port("demo", config))
        self.assertNotEqual(winlix.ssh_port("demo", config), winlix.ssh_port("other", config))

    def test_rdp_scale_matches_xwayland_supersampling(self):
        self.assertEqual(winlix._display_scale(3072, 1920, 1.25), 200)
        self.assertEqual(winlix._display_scale(1920, 1920, 1), 100)

    def test_rdp_uses_local_forward_and_dynamic_resolution(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)):
            folder = Path(temporary) / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            config = {"network": True, "windows_user": "admin", "rdp_port": 0}
            with patch.object(winlix, "qmp", return_value={"running": True}), patch.object(
                winlix.shutil, "which", return_value="/usr/bin/xfreerdp"
            ), patch.object(winlix.subprocess, "run") as execute, contextlib.redirect_stdout(io.StringIO()):
                winlix.run_rdp("demo", config, scale=200)
            arguments = execute.call_args.args[0]
            self.assertIn(f"/v:127.0.0.1:{winlix.rdp_port('demo', config)}", arguments)
            self.assertIn("+dynamic-resolution", arguments)
            self.assertIn("/scale-desktop:200", arguments)
            self.assertIn("/cert:tofu", arguments)

    def test_prepare_rdp_stages_admin_scripts(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(winlix, "DATA", Path(temporary)):
            folder = Path(temporary) / "vms/demo"
            folder.mkdir(parents=True)
            (folder / "windows.qcow2").write_bytes(b"qcow2")
            with contextlib.redirect_stdout(io.StringIO()):
                winlix.prepare_rdp("demo")
            self.assertTrue((folder / "shared/Winlix-Enable-RDP.ps1").is_file())
            self.assertTrue((folder / "shared/Winlix-Enable-RDP.cmd").is_file())


if __name__ == "__main__":
    unittest.main()
