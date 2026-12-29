"""Comandos do Winlix para administrar máquinas QEMU por usuário."""
import argparse
import contextlib
import fcntl
import getpass
import json
import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from xml.sax.saxutils import escape

ASSETS = Path(__file__).resolve().parent
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "winlix"
CONFIG = Path(os.environ.get("WINLIX_CONFIG_DIR", "/etc/winlix"))
DEFAULTS = ASSETS / "winlix.toml"
if not DEFAULTS.is_file():
    DEFAULTS = ASSETS.parent / "etc/winlix.toml"


class WinlixError(Exception):
    pass


def read_config(name):
    config = {}
    paths = (DEFAULTS, CONFIG / "winlix.toml", CONFIG / "vms" / f"{name}.toml")
    for path in paths:
        if path.is_file():
            with path.open("rb") as stream:
                values = tomllib.load(stream)
            unknown = values.keys() - {
                "ram_mib", "cpus", "disk_gib", "network", "acceleration",
                "usb_devices", "windows_user", "auto_logon", "password_file", "iso", "display",
            }
            if unknown:
                raise WinlixError(f"{path}: chaves desconhecidas: {', '.join(sorted(unknown))}")
            config.update(values)
    for key in ("ram_mib", "cpus", "disk_gib"):
        if type(config[key]) is not int or config[key] < 1:
            raise WinlixError(f"{key} deve ser um inteiro positivo.")
    for key in ("network", "auto_logon"):
        if type(config[key]) is not bool:
            raise WinlixError(f"{key} deve ser true ou false.")
    for key in ("windows_user", "password_file", "iso"):
        if not isinstance(config[key], str):
            raise WinlixError(f"{key} deve ser texto.")
    devices = config["usb_devices"]
    if not isinstance(devices, list) or any(
        not isinstance(device, str) or not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", device)
        for device in devices
    ):
        raise WinlixError("usb_devices deve ser uma lista de IDs VID:PID hexadecimais.")
    if config["acceleration"] not in ("auto", "kvm", "tcg"):
        raise WinlixError("acceleration deve ser auto, kvm ou tcg.")
    if config["display"] not in ("gtk", "none"):
        raise WinlixError("display deve ser gtk ou none.")
    return config


def directory(name):
    return DATA / "vms" / name


def monitor_path(name):
    # Linux limita o comprimento do caminho de um socket Unix.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "winlix" / f"{name}.sock"
    return directory(name) / "qmp.sock"


@contextlib.contextmanager
def locked(name):
    folder = directory(name)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "operation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def qmp(name, command):
    path = monitor_path(name)
    if not path.is_socket():
        return None
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(2)
        try:
            connection.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        with connection.makefile("rwb") as stream:
            greeting = json.loads(stream.readline())
            if "QMP" not in greeting:
                raise WinlixError(f"Resposta inesperada no monitor de {name}.")
            response = None
            for request in ("qmp_capabilities", command):
                stream.write(json.dumps({"execute": request}).encode() + b"\n")
                stream.flush()
                while True:
                    line = stream.readline()
                    if not line:
                        if request == "quit":
                            return {}
                        raise WinlixError(f"O monitor de {name} foi desconectado.")
                    response = json.loads(line)
                    if "event" not in response:
                        break
                if "error" in response:
                    raise WinlixError(response["error"]["desc"])
            return response["return"]


def list_vms():
    root = DATA / "vms"
    running = False
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", folder.name):
                continue
            status = qmp(folder.name, "query-status")
            if status is not None:
                pid_file = folder / "qemu.pid"
                try:
                    pid = pid_file.read_text().strip()
                except FileNotFoundError:
                    pid = "—"
                print(f"{folder.name}\tPID {pid}\t{status['status']}")
                running = True
    if not running:
        print("Nenhuma VM do Winlix ativa para este usuário.")


def stop_vm(name, force, timeout):
    with locked(name):
        command = "quit" if force else "system_powerdown"
        if qmp(name, command) is None:
            print(f"{name} já está desligada.")
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if qmp(name, "query-status") is None:
                print(f"{name} desligada.")
                return
            time.sleep(0.25)
        raise WinlixError(f"{name} continua ativa. Verifique o Windows ou use stop --force.")


def windows_password(config):
    filename = config["password_file"]
    if filename:
        path = Path(filename)
        if not path.is_absolute() or path.stat().st_mode & 0o007:
            raise WinlixError("password_file deve ser absoluto e inacessível a outros usuários.")
        password = path.read_text().rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            raise WinlixError("Use um terminal ou configure password_file para instalar.")
        password = getpass.getpass("Senha da conta local do Windows: ")
        if password != getpass.getpass("Repita a senha: "):
            raise WinlixError("As senhas são diferentes.")
    if not password or any(ord(char) < 32 for char in password):
        raise WinlixError("Use uma senha não vazia e sem caracteres de controle.")
    return password


def make_media(image, folder, config=None):
    shared = folder / "shared"
    shared.mkdir(exist_ok=True)
    if config is None and not any(shared.iterdir()):
        return False
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        stage = Path(temporary)
        shutil.copytree(shared, stage / "Winlix")
        if config is not None:
            shutil.copyfile(ASSETS / "firstlogon.ps1", stage / "firstlogon.ps1")
            xml = (ASSETS / "autounattend.xml").read_text()
            if not config["auto_logon"]:
                xml = re.sub(r"\s*<AutoLogon>.*?</AutoLogon>", "", xml, flags=re.S)
            replacements = {
                "WINLIX_USER": config["windows_user"],
                "WINLIX_PASSWORD": windows_password(config),
                "WINLIX_COMPUTER": "WINLIX",
            }
            xml = re.sub("|".join(replacements), lambda match: escape(replacements[match[0]]), xml)
            (stage / "autounattend.xml").write_text(xml)
        subprocess.run(
            ["genisoimage", "-quiet", "-J", "-joliet-long", "-R", "-V", "WINLIX",
             "-o", str(image), str(stage)], check=True,
        )
    return True


def qemu_value(path):
    return str(path).replace(",", ",,")


def launch(name, config, iso, manual=False):
    folder = directory(name)
    monitor = monitor_path(name)
    with locked(name):
        if qmp(name, "query-status") is not None:
            raise WinlixError(f"{name} já está ativa.")
        log = folder / "qemu.log"
        disk = folder / "windows.qcow2"
        pid_file = folder / "qemu.pid"
        if iso is not None and disk.exists():
            raise WinlixError(f"Já existe um disco em {disk}. Use start ou outro nome de VM.")
        if iso is None and not disk.is_file():
            raise WinlixError(f"{name} ainda não tem disco. Use install --iso.")
        monitor.parent.mkdir(parents=True, exist_ok=True)
        monitor.unlink(missing_ok=True)
        kvm_available = os.access("/dev/kvm", os.R_OK | os.W_OK)
        acceleration = config["acceleration"]
        if acceleration == "kvm" and not kvm_available:
            raise WinlixError("KVM indisponível para este usuário em /dev/kvm.")
        if acceleration == "auto":
            acceleration = "kvm" if kvm_available else "tcg"
        args = [
            "qemu-system-x86_64", "-name", f"winlix-{name}",
            "-machine", f"q35,accel={acceleration}",
            "-cpu", "host" if acceleration == "kvm" else "max",
            "-m", str(config["ram_mib"]), "-smp", str(config["cpus"]),
            "-rtc", "base=localtime", "-display", config["display"], "-vga", "std",
            "-qmp", f"unix:{qemu_value(monitor)},server=on,wait=off",
            "-pidfile", str(pid_file), "-device", "qemu-xhci,id=xhci",
            "-device", "usb-tablet,bus=xhci.0",
            "-nic", "user,model=e1000e" if config["network"] else "none",
            "-drive", f"file={qemu_value(disk)},if=none,id=hd,format=qcow2,discard=unmap",
            "-device", "ide-hd,drive=hd,bus=ide.0,bootindex=1",
        ]
        if iso is not None:
            args += ["-drive", f"file={qemu_value(iso)},if=none,id=win,media=cdrom,readonly=on",
                     "-device", "ide-cd,drive=win,bus=ide.1,bootindex=2"]
        for index, device in enumerate(dict.fromkeys(i.lower() for i in config["usb_devices"])):
            vendor, product = device.split(":")
            args += ["-device", f"usb-host,bus=xhci.0,vendorid=0x{vendor},productid=0x{product},id=usb{index}"]
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            media = Path(temporary) / "winlix.iso"
            if make_media(media, folder, config if iso is not None and not manual else None):
                args += ["-drive", f"file={qemu_value(media)},if=none,id=tools,media=cdrom,readonly=on",
                         "-device", "ide-cd,drive=tools,bus=ide.2"]
            if iso is not None:
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk),
                                f"{config['disk_gib']}G"], check=True)
            try:
                with log.open("wb") as output:
                    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output,
                                               stderr=subprocess.STDOUT, start_new_session=True)
                for _ in range(100):
                    if process.poll() is not None:
                        raise WinlixError(f"QEMU encerrou durante a inicialização. Consulte {log}.")
                    # O socket pode aparecer antes de o QEMU abrir as mídias de instalação.
                    status = qmp(name, "query-status")
                    if status and status["running"]:
                        print(f"{name} iniciada (PID {process.pid}, {acceleration.upper()}).")
                        return
                    time.sleep(0.1)
                raise WinlixError(f"O QEMU não confirmou a inicialização. Consulte {log}.")
            except Exception:
                if "process" in locals() and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                if iso is not None:
                    disk.unlink(missing_ok=True)
                raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="winlix", description="Gerencie VMs Windows do Winlix no Linux.")
    parser.add_argument("--vm", default="default", help="nome da VM (padrão: default)")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", aliases=["ps"], help="listar VMs ativas e seus PIDs")
    commands.add_parser("start", help="iniciar uma VM já instalada")
    commands.add_parser("share", help="criar e mostrar a pasta do CD compartilhado")
    exchange = commands.add_parser("exchange", help="transferir arquivos entre a VM e o host")
    exchange.add_argument("--port", type=int, default=8000)
    install = commands.add_parser("install", help="criar uma VM a partir de uma ISO do Windows")
    install.add_argument("--iso", help="caminho da ISO oficial do Windows")
    install.add_argument("--manual", action="store_true", help="usar o instalador interativo")
    stop = commands.add_parser("stop", help="solicitar o desligamento via ACPI")
    stop.add_argument("--force", action="store_true", help="desligar abruptamente pelo QEMU")
    stop.add_argument("--timeout", type=int, default=60, help="tempo de espera em segundos")
    arguments = parser.parse_args()
    name = arguments.vm
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,30}", name):
        parser.error("--vm aceita até 31 caracteres: letras minúsculas, números e hífen.")
    if arguments.action in ("list", "ps"):
        list_vms()
    elif arguments.action == "stop":
        if arguments.timeout < 1:
            parser.error("--timeout deve ser positivo.")
        stop_vm(name, arguments.force, arguments.timeout)
    elif arguments.action == "exchange":
        if not 0 <= arguments.port <= 65535:
            parser.error("--port deve estar entre 0 e 65535.")
        spec = importlib.util.spec_from_file_location("winlix_exchange", ASSETS / "exchange.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.serve(directory(name) / "exchange", arguments.port)
    elif arguments.action == "share":
        shared = directory(name) / "shared"
        shared.mkdir(parents=True, exist_ok=True)
        print(shared)
    else:
        config = read_config(name)
        if arguments.action == "install":
            iso = arguments.iso or config["iso"]
            if not iso or Path(iso).suffix.lower() != ".iso" or not Path(iso).expanduser().is_file():
                raise WinlixError("Informe uma ISO completa com install --iso /caminho/windows.iso.")
            if not arguments.manual and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,19}", config["windows_user"]):
                raise WinlixError("windows_user deve ter até 20 letras ASCII, números, hífen ou sublinhado.")
            launch(name, config, Path(iso).expanduser().resolve(), arguments.manual)
        else:
            launch(name, config, None)


if __name__ == "__main__":
    try:
        main()
    except (WinlixError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"winlix: {error}")
