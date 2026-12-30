"""Comandos do Winlix para administrar máquinas QEMU por usuário."""
import argparse
import base64
import contextlib
import difflib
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
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

ASSETS = Path(__file__).resolve().parent
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "winlix"
CONFIG = Path(os.environ.get("WINLIX_CONFIG_DIR", "/etc/winlix"))
USER_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "winlix"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")
IMAGE_PROTOCOL = "winlix-image/v1"
RESOURCES = ("cpus", "ram_mib", "disk_gib")
BANNER = """    ██   ██  ███████  ██   ██  ██       ███████  ██   ██
    ██   ██     ██    ███  ██  ██          ██     ██ ██
    ██   ██     ██    ██ █ ██  ██          ██      ███
    ██ █ ██     ██    ██  ███  ██          ██      ███
    ███ ███     ██    ██   ██  ██          ██     ██ ██
    ██   ██  ███████  ██   ██  ███████  ███████  ██   ██"""
DEFAULTS = ASSETS / "winlix.toml"
if not DEFAULTS.is_file():
    DEFAULTS = ASSETS.parent / "etc/winlix.toml"


class WinlixError(Exception):
    pass


def config_paths(name):
    yield DEFAULTS
    for base in (CONFIG, USER_CONFIG):
        yield base / "winlix.toml"
        yield from sorted((base / "conf.d").glob("*.toml"))
        yield base / "vms" / f"{name}.toml"


def read_config(name, overrides=None):
    config = {}
    for path in config_paths(name):
        if path.is_file():
            with path.open("rb") as stream:
                values = tomllib.load(stream)
            unknown = values.keys() - {
                "ram_mib", "cpus", "disk_gib", "network", "acceleration",
                "usb_devices", "windows_user", "auto_logon", "password_file", "iso", "display",
                "fullscreen", "ssh_port", "rdp_port", "video",
                "iso_locale",
            }
            if unknown:
                raise WinlixError(f"{path}: chaves desconhecidas: {', '.join(sorted(unknown))}")
            config.update(values)
    config.update(overrides or {})
    for key in ("ram_mib", "cpus", "disk_gib"):
        if type(config[key]) is not int or config[key] < 1:
            raise WinlixError(f"{key} deve ser um inteiro positivo.")
    for key in ("network", "auto_logon", "fullscreen"):
        if type(config[key]) is not bool:
            raise WinlixError(f"{key} deve ser true ou false.")
    for key in ("windows_user", "password_file", "iso", "iso_locale"):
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
    if config["display"] not in ("gtk", "spice", "rdp", "none"):
        raise WinlixError("display deve ser gtk, spice, rdp ou none.")
    if config["video"] not in ("std", "qxl"):
        raise WinlixError("video deve ser std ou qxl.")
    if config["video"] == "qxl" and config["display"] != "spice":
        raise WinlixError("video qxl exige display spice.")
    if config["fullscreen"] and config["display"] == "none":
        raise WinlixError("fullscreen exige display gtk, spice ou rdp.")
    if config["display"] == "rdp" and not config["network"]:
        raise WinlixError("display rdp exige rede ligada na VM.")
    if type(config["ssh_port"]) is not int or not 0 <= config["ssh_port"] <= 65535:
        raise WinlixError("ssh_port deve estar entre 0 e 65535 (0 escolhe automaticamente).")
    if type(config["rdp_port"]) is not int or not 0 <= config["rdp_port"] <= 65535:
        raise WinlixError("rdp_port deve estar entre 0 e 65535 (0 escolhe automaticamente).")
    if config["rdp_port"] and config["rdp_port"] == ssh_port(name, config):
        raise WinlixError("rdp_port deve ser diferente da porta SSH da VM.")
    return config


def ssh_port(name, config):
    return config["ssh_port"] or 22000 + zlib.crc32(name.encode()) % 20000


def rdp_port(name, config):
    return config["rdp_port"] or 43000 + zlib.crc32(name.encode()) % 20000


def _display_scale(x_width, physical_width, monitor_scale):
    if physical_width <= 0 or monitor_scale <= 0:
        return 100
    value = round(100 * x_width * monitor_scale / physical_width)
    return value if 100 <= value <= 500 else 100


def automatic_rdp_scale():
    """Account for XWayland supersampling on a single GNOME monitor."""
    if os.environ.get("XDG_SESSION_TYPE") != "wayland":
        return 100
    try:
        import gi
        gi.require_version("Gio", "2.0")
        from gi.repository import Gio
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        reply = bus.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                              "org.gnome.Mutter.DisplayConfig", "GetCurrentState", None, None,
                              Gio.DBusCallFlags.NONE, 2000, None)
        _, monitors, logical, _ = reply.unpack()
        if len(monitors) != 1 or len(logical) != 1:
            return 100
        modes = [mode for mode in monitors[0][1] if mode[6].get("is-current")]
        if len(modes) != 1:
            return 100
        output = subprocess.check_output(["xrandr", "--current"], text=True, timeout=2)
        match = re.search(r"\bcurrent (\d+) x (\d+)\b", output)
        return _display_scale(int(match[1]), modes[0][1], logical[0][2]) if match else 100
    except Exception:
        return 100


def run_rdp(name, config, user=None, port=None, scale=None, windowed=False):
    if not (directory(name) / "windows.qcow2").is_file():
        raise WinlixError(f"{name} ainda não tem um disco instalado.")
    if not config["network"]:
        raise WinlixError(f"A rede de {name} está desligada. Use winlix config {name} --network.")
    if qmp(name, "query-status") is None:
        raise WinlixError(f"Inicie {name} antes de acessar via RDP.")
    client = shutil.which("xfreerdp") or shutil.which("xfreerdp3")
    if client is None:
        raise WinlixError("Instale freerdp-x11 no host para usar RDP.")
    user = user or config["windows_user"]
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", user):
        raise WinlixError("Informe um usuário Windows válido com --user.")
    port = port if port is not None else rdp_port(name, config)
    if type(port) is not int or not 1 <= port <= 65535:
        raise WinlixError("A porta RDP deve estar entre 1 e 65535.")
    scale = automatic_rdp_scale() if scale is None else scale
    if type(scale) is not int or not 100 <= scale <= 500:
        raise WinlixError("A escala RDP deve estar entre 100 e 500 por cento.")
    command = [client, f"/v:127.0.0.1:{port}", f"/u:{user}", "/d:.",
               "+dynamic-resolution", f"/scale-desktop:{scale}", "/cert:tofu"]
    command.append("/size:80%" if windowed else "/f")
    print(f"RDP de {name}: escala {scale}% · porta local {port}.", flush=True)
    subprocess.run(command, check=True)


def rdp_ready(port):
    request = bytes.fromhex("030000130ee000000000000100080003000000")
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as connection:
            connection.settimeout(2)
            connection.sendall(request)
            return connection.recv(4).startswith(b"\x03\x00")
    except OSError:
        return False


def rdp_viewer_worker(name):
    config = read_config(name)
    port = rdp_port(name, config)
    for _ in range(3600):
        if qmp(name, "query-status") is None:
            return
        if rdp_ready(port):
            os.environ["FREERDP_ASKPASS"] = str(ASSETS / "rdp-askpass.sh")
            try:
                run_rdp(name, config, port=port, windowed=not config["fullscreen"])
                return
            except subprocess.CalledProcessError:
                time.sleep(5)
                if qmp(name, "query-status") is None:
                    return
                if rdp_ready(port):
                    raise
                print(f"RDP de {name} desconectou durante a reinicialização do Windows; aguardando reconexão.", flush=True)
        time.sleep(2)
    raise WinlixError(f"RDP não respondeu em {name} após 2 horas. Confira o serviço Windows e a regra de firewall.")


def open_rdp_viewer(name, folder):
    command = [sys.executable, "-I", str(ASSETS / "winlix.py"), "_rdp-viewer", name]
    try:
        with (folder / "viewer.log").open("ab") as output:
            subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                             stderr=subprocess.STDOUT, start_new_session=True)
        print(f"O RDP de {name} abrirá quando o Windows concluir a inicialização.", flush=True)
    except OSError as error:
        print(f"Não foi possível abrir RDP: {error}. A VM permanece ativa.")


def prepare_ssh(name):
    if not (directory(name) / "windows.qcow2").is_file():
        raise WinlixError(f"{name} ainda não tem um disco instalado.")
    shared = directory(name) / "shared"
    shared.mkdir(parents=True, exist_ok=True)
    for filename in ("Winlix-Enable-SSH.ps1", "Winlix-Enable-SSH.cmd"):
        source = ASSETS / filename
        destination = shared / filename
        if destination.exists() and destination.read_bytes() != source.read_bytes():
            raise WinlixError(f"{destination} já existe com conteúdo diferente; escolha outro destino.")
        if not destination.exists():
            shutil.copyfile(source, destination)
    print(f"Arquivos para ativar SSH preparados em {shared}.")
    print("Inicie a VM e execute Winlix-Enable-SSH.cmd como administrador na unidade de CD do Winlix.")


def prepare_rdp(name):
    if not (directory(name) / "windows.qcow2").is_file():
        raise WinlixError(f"{name} ainda não tem um disco instalado.")
    shared = directory(name) / "shared"
    shared.mkdir(parents=True, exist_ok=True)
    for filename in ("Winlix-Enable-RDP.ps1", "Winlix-Enable-RDP.cmd"):
        source = ASSETS / filename
        destination = shared / filename
        if destination.exists() and destination.read_bytes() != source.read_bytes():
            raise WinlixError(f"{destination} já existe com conteúdo diferente; escolha outro destino.")
        if not destination.exists():
            shutil.copyfile(source, destination)
    print(f"Arquivos para ativar RDP preparados em {shared}.")
    print("Inicie a VM e execute Winlix-Enable-RDP.cmd como administrador na unidade de CD do Winlix.")


def ssh_arguments(name, config, user=None, port=None):
    if not (directory(name) / "windows.qcow2").is_file():
        raise WinlixError(f"{name} ainda não tem um disco instalado.")
    if not config["network"]:
        raise WinlixError(f"A rede de {name} está desligada. Use winlix config {name} --network.")
    if qmp(name, "query-status") is None:
        raise WinlixError(f"Inicie {name} antes de acessar via SSH.")
    if shutil.which("ssh") is None:
        raise WinlixError("Instale openssh-client no host para usar SSH.")
    user = user or config["windows_user"]
    if not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", user):
        raise WinlixError("Informe um usuário Windows válido com --user.")
    port = port if port is not None else ssh_port(name, config)
    if type(port) is not int or not 1 <= port <= 65535:
        raise WinlixError("A porta SSH deve estar entre 1 e 65535.")
    return ["ssh", "-p", str(port), "-o", f"HostKeyAlias=winlix-{name}",
            "-o", "CheckHostIP=no", "-o", "ConnectTimeout=10", f"{user}@127.0.0.1"]


def run_ssh(name, config, user=None, port=None, command=None, script=None):
    connection = ssh_arguments(name, config, user, port)
    if command is not None:
        encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
        subprocess.run([*connection, f"powershell.exe -NoProfile -NonInteractive -EncodedCommand {encoded}"],
                       check=True)
    elif script is not None:
        path = Path(script).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".ps1":
            raise WinlixError("--script deve apontar para um arquivo .ps1 existente no host.")
        with path.open("rb") as source:
            subprocess.run([*connection,
                            "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command -"],
                           stdin=source, check=True)
    else:
        subprocess.run(connection, check=True)


def set_vm_setting(name, key, value):
    """Persist a top-level VM setting without disturbing other VM settings."""
    path = USER_CONFIG / "vms" / f"{name}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    original = path.read_text() if path.exists() else ""
    setting = f"{key} = {value}"
    if re.search(rf"(?m)^\s*{key}\s*=", original):
        updated = re.sub(rf"(?m)^\s*{key}\s*=.*$", setting, original, count=1)
    else:
        section = re.search(r"(?m)^\s*\[", original)
        if section:
            updated = original[:section.start()].rstrip() + "\n" + setting + "\n\n" + original[section.start():]
        else:
            updated = original.rstrip() + ("\n" if original.strip() else "") + setting + "\n"
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=f".{name}-",
                                     delete=False) as output:
        temporary = Path(output.name)
        output.write(updated)
    try:
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def set_vm_network(name, enabled):
    set_vm_setting(name, "network", "true" if enabled else "false")
    print(f"Rede de {name}: {'ligada' if enabled else 'desligada'}.")


def directory(name):
    return DATA / "vms" / name


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, ASSETS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_image_profile(path, media):
    if path is None:
        return None
    with Path(path).expanduser().open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise WinlixError("O perfil da imagem excedeu 64 KiB.")
    profile = json.loads(data)
    if not isinstance(profile, dict) or profile.get("protocol") != IMAGE_PROTOCOL or profile.get("format") != media:
        raise WinlixError(f"O perfil deve seguir {IMAGE_PROTOCOL} e declarar o formato {media}.")
    name = profile.get("name")
    if not isinstance(name, str) or not name.strip():
        raise WinlixError("O perfil da imagem precisa de um nome.")
    requirements = profile.get("requirements")
    if not isinstance(requirements, dict) or requirements.get("architecture") != "x86_64":
        raise WinlixError("O perfil deve declarar arquitetura x86_64.")
    unknown = requirements.keys() - {*RESOURCES, "architecture", "usb_devices"}
    if unknown:
        raise WinlixError(f"Requisitos desconhecidos no perfil: {', '.join(sorted(unknown))}.")
    for key in RESOURCES:
        value = requirements.get(key)
        if type(value) is not int or value < 1:
            raise WinlixError(f"O perfil exige um inteiro positivo para {key}.")
    devices = requirements.get("usb_devices", [])
    if not isinstance(devices, list) or any(
        not isinstance(device, str) or not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", device)
        for device in devices
    ):
        raise WinlixError("Os dispositivos USB do perfil devem usar o formato VID:PID.")
    return {"protocol": IMAGE_PROTOCOL, "format": media, "name": name,
            "requirements": {**{key: requirements[key] for key in RESOURCES},
                             "architecture": "x86_64", "usb_devices": [d.lower() for d in devices]}}


def saved_image_profile(folder):
    path = folder / "image-profile.json"
    return load_image_profile(path, "qcow2") if path.is_file() else None


def apply_image_requirements(config, profile, explicit=()):
    if profile is None:
        return
    minimum = profile["requirements"]
    for key in RESOURCES:
        if config[key] < minimum[key]:
            if key in explicit:
                raise WinlixError(f"{profile['name']} exige pelo menos {minimum[key]} para {key}.")
            config[key] = minimum[key]
    config["usb_devices"] = list(dict.fromkeys([
        *(device.lower() for device in config["usb_devices"]), *minimum["usb_devices"],
    ]))


def store_image_profile(folder, profile):
    path = folder / "image-profile.json"
    if profile is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        pending = Path(temporary) / path.name
        pending.write_text(json.dumps({**profile, "format": "qcow2"}, indent=2) + "\n")
        pending.replace(path)


def valid_name(value):
    if not NAME.fullmatch(value):
        raise argparse.ArgumentTypeError("use até 31 letras minúsculas, números e hífens.")
    return value


def alias_path(label):
    return DATA / "aliases" / label


def alias_target(path):
    try:
        target = os.readlink(path)
    except FileNotFoundError:
        return None
    if not NAME.fullmatch(target):
        raise WinlixError(f"O apelido {path.name} tem um destino inválido.")
    return target


@contextlib.contextmanager
def namespace_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / "names.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def resolve_vm(label):
    return alias_target(alias_path(label)) or label


def manage_alias(label, vm=None, remove=False):
    path = alias_path(label)
    with namespace_lock():
        current = alias_target(path)
        if remove:
            if current is None:
                raise WinlixError(f"Apelido inexistente: {label}.")
            path.unlink()
            print(f"Apelido removido: {label}.")
            return
        name = resolve_vm(vm)
        if not (directory(name) / "windows.qcow2").is_file():
            raise WinlixError(f"{name} ainda não tem um disco instalado.")
        has_config = any((base / "vms" / f"{label}.toml").exists() for base in (CONFIG, USER_CONFIG))
        if label == "default" or directory(label).exists() or has_config:
            raise WinlixError(f"{label} já é um nome reservado de VM.")
        if current is not None and current != name:
            raise WinlixError(f"O apelido {label} já está associado a {current}.")
        if current is None:
            path.parent.mkdir(exist_ok=True)
            path.symlink_to(name)
        print(f"{label} → {name}")


def monitor_path(name):
    # Linux limita o comprimento do caminho de um socket Unix.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "winlix" / f"{name}.sock"
    return directory(name) / "qmp.sock"


@contextlib.contextmanager
def locked(name):
    locks = DATA / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / f"{name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def qmp(name, command):
    candidates = dict.fromkeys((monitor_path(name), directory(name) / "qmp.sock",
                                Path(f"/run/user/{os.getuid()}/winlix/{name}.sock")))
    for path in candidates:
        if not path.is_socket():
            continue
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(2)
            try:
                connection.connect(str(path))
            except (FileNotFoundError, ConnectionRefusedError):
                continue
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
    return None


def process_active(name):
    """Detect a QEMU process even when its monitor socket is missing."""
    try:
        pid = int((directory(name) / "qemu.pid").read_text().strip())
        command = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")
    except (FileNotFoundError, ValueError, OSError):
        return False
    return bool(command and b"qemu-system-x86_64" in command[0]
                and b"-name" in command and f"winlix-{name}".encode() in command)


def active_vm_names():
    root = DATA / "vms"
    return [folder.name for folder in sorted(root.glob("*"))
            if folder.is_dir() and (folder / "windows.qcow2").is_file()
            and (qmp(folder.name, "query-status") is not None or process_active(folder.name))]


def list_vms(active_only=False):
    root = DATA / "vms"
    aliases = {}
    alias_root = DATA / "aliases"
    if alias_root.is_dir():
        for path in sorted(alias_root.iterdir()):
            if path.is_symlink() and (target := alias_target(path)) is not None:
                aliases.setdefault(target, []).append(path.name)
    found = False
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            if not folder.is_dir() or not NAME.fullmatch(folder.name) or not (folder / "windows.qcow2").is_file():
                continue
            status = qmp(folder.name, "query-status")
            if active_only and status is None:
                continue
            if status is not None:
                pid_file = folder / "qemu.pid"
                try:
                    pid = pid_file.read_text().strip()
                except FileNotFoundError:
                    pid = "—"
                state = f"PID {pid}\t{status['status']}"
            else:
                state = "desligada"
            labels = aliases.get(folder.name, ())
            suffix = f"\tapelidos: {', '.join(labels)}" if labels else ""
            print(f"{folder.name}\t{state}{suffix}")
            found = True
    if not found:
        print("Nenhuma VM do Winlix ativa para este usuário." if active_only
              else "Nenhuma VM do Winlix criada para este usuário.")


def doctor_vm(name):
    folder = directory(name)
    disk = folder / "windows.qcow2"
    if not disk.is_file():
        raise WinlixError(f"VM inexistente ou sem disco: {name}.")
    config = read_config(name)
    profile = saved_image_profile(folder)
    apply_image_requirements(config, profile)
    problems = []

    def report(label, good, advice):
        print(f"{'OK' if good else 'FALHA'}  {label}" + (f" — {advice}" if not good else ""))
        if not good:
            problems.append(label)

    for command in ("qemu-system-x86_64", "qemu-img"):
        report(command, shutil.which(command) is not None, f"instale o pacote que fornece {command}")
    if config["display"] == "spice":
        report("virt-viewer", shutil.which("remote-viewer") is not None,
               "instale virt-viewer para abrir a janela SPICE")
    if config["display"] == "rdp":
        report("FreeRDP", bool(shutil.which("xfreerdp") or shutil.which("xfreerdp3")),
               "instale freerdp-x11 para a visualização dinâmica")
        report("zenity", shutil.which("zenity") is not None,
               "instale zenity para informar a senha do Windows")
    kvm = Path("/dev/kvm")
    usable_kvm = kvm.exists() and os.access(kvm, os.R_OK | os.W_OK)
    if config["acceleration"] == "kvm":
        report("KVM exigido", usable_kvm, "verifique /dev/kvm e a participação no grupo kvm")
    elif config["acceleration"] == "auto" and not usable_kvm:
        print("AVISO  sem KVM: a VM usará TCG, que é mais lento; verifique /dev/kvm")
    print(f"Aceleração prevista: {'KVM' if usable_kvm and config['acceleration'] != 'tcg' else 'TCG'}")
    free_gib = shutil.disk_usage(folder).free / 1024**3
    report(f"espaço livre: {free_gib:.1f} GiB", free_gib >= 2,
           "libere pelo menos 2 GiB no filesystem da VM")
    if shutil.which("qemu-img"):
        try:
            capacity = disk_size(disk, force_share=True) / 1024**3
            minimum = profile["requirements"]["disk_gib"] if profile else config["disk_gib"]
            report(f"disco virtual: {capacity:.1f} GiB", capacity >= minimum,
                   f"o perfil requer {minimum} GiB")
        except (OSError, ValueError, subprocess.SubprocessError):
            report("formato do disco", False, "qemu-img não conseguiu ler o QCOW2")
    print(f"Perfil: {profile['name'] if profile else 'sem perfil de imagem'}")
    print(f"Rede da VM: {'ligada' if config['network'] else 'desligada'}")
    for identifier in config["usb_devices"]:
        vendor, product = identifier.lower().split(":")
        found = []
        for device in Path("/sys/bus/usb/devices").glob("*"):
            try:
                if (device / "idVendor").read_text().strip().lower() != vendor or \
                        (device / "idProduct").read_text().strip().lower() != product:
                    continue
                bus = int((device / "busnum").read_text())
                number = int((device / "devnum").read_text())
                found.append(Path(f"/dev/bus/usb/{bus:03d}/{number:03d}"))
            except (OSError, ValueError):
                continue
        if not found:
            report(f"USB {identifier}", False, "dispositivo não conectado; confira com lsusb")
        else:
            accessible = [path for path in found if os.access(path, os.R_OK | os.W_OK)]
            report(f"USB {identifier}: {', '.join(map(str, found))}", bool(accessible),
                   "dispositivo conectado, mas sem acesso; reconecte-o para aplicar a regra udev")
    print(f"Diagnóstico: {len(problems)} problema(s).")
    return not problems


def stop_vm(name, force, timeout):
    if not directory(name).is_dir():
        candidates = [path.name for path in (DATA / "vms").glob("*") if path.is_dir()]
        nearest = difflib.get_close_matches(name, candidates, n=1, cutoff=0.4)
        suggestion = f" Você quis dizer {nearest[0]}?" if nearest else ""
        raise WinlixError(f"VM inexistente: {name}.{suggestion}")
    with locked(name):
        command = "quit" if force else "system_powerdown"
        if qmp(name, command) is None:
            if process_active(name):
                raise WinlixError(f"{name} parece ativa, mas o monitor QMP não responde. "
                                  "Confira o socket e o PID da VM antes de tentar novamente.")
            print(f"{name} já está desligada.")
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                status = qmp(name, "query-status")
            except (ConnectionResetError, BrokenPipeError):
                time.sleep(0.1)
                continue
            if status is None:
                print(f"{name} desligada.")
                return
            time.sleep(0.25)
        raise WinlixError(f"{name} continua ativa. Verifique o Windows ou use stop --force.")


def export_disk(name, output):
    source = directory(name) / "windows.qcow2"
    if not source.is_file():
        raise WinlixError(f"{name} ainda não tem disco para exportar.")
    destination = Path(output).expanduser().absolute()
    if destination.suffix.lower() != ".qcow2":
        raise WinlixError("A saída da exportação deve terminar em .qcow2.")
    if destination.exists() or destination.is_symlink():
        raise WinlixError(f"O destino já existe: {destination}.")
    with locked(name):
        if qmp(name, "query-status") is not None:
            raise WinlixError(f"Desligue {name} antes de exportar o disco.")
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            image = Path(temporary) / "windows.qcow2"
            subprocess.run(["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2",
                            "-c", str(source), str(image)], check=True)
            os.link(image, destination)
    print(destination)


def import_disk(name, input_path, profile=None):
    source = Path(input_path).expanduser().resolve()
    if not source.is_file():
        raise WinlixError(f"Disco de origem não encontrado: {source}.")
    folder = directory(name)
    with locked(name):
        disk = folder / "windows.qcow2"
        if disk.exists() or qmp(name, "query-status") is not None:
            raise WinlixError(f"{name} já tem uma VM. Escolha outro nome.")
        require_disk_capacity(source, profile)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            pending = Path(temporary) / "windows.qcow2"
            subprocess.run(["qemu-img", "convert", "-f", "qcow2", "-O", "qcow2",
                            str(source), str(pending)], check=True)
            splash = source.with_name("boot.bmp")
            staged_splash = pending.with_name("boot.bmp")
            if profile and splash.is_file():
                shutil.copyfile(splash, staged_splash)
            os.link(pending, disk)
            installed_splash = False
            try:
                if staged_splash.exists():
                    os.link(staged_splash, folder / "boot.bmp")
                    installed_splash = True
                store_image_profile(folder, profile)
            except OSError:
                if installed_splash:
                    (folder / "boot.bmp").unlink()
                disk.unlink()
                raise
    print(f"Disco importado. Inicie com winlix start {name}.")


def removal_targets(name, delete_volume):
    folder = directory(name)
    removed = DATA / "removed"
    archives = sorted(path for path in removed.glob(f"{name}-*")
                      if path.is_dir() and not path.is_symlink()
                      and re.fullmatch(rf"{re.escape(name)}-[a-z0-9_]{{8}}", path.name))
    user_config = USER_CONFIG / "vms" / f"{name}.toml"
    aliases = [path for path in (DATA / "aliases").glob("*")
               if path.is_symlink() and os.readlink(path) == name]
    runtime_socket = monitor_path(name)
    lock_file = DATA / "locks" / f"{name}.lock"
    paths = [*( [folder] if folder.is_dir() else []),
             *(archives if delete_volume else []), *aliases]
    paths += [path for path in (user_config, runtime_socket, lock_file) if path.exists()]
    return paths


def path_bytes(path):
    if path.is_symlink():
        return 0
    if path.is_file():
        return path.stat().st_size
    total = 0
    for root, _, files in os.walk(path, followlinks=False):
        for filename in files:
            entry = Path(root) / filename
            if not entry.is_symlink():
                total += entry.stat().st_size
    return total


def preview_remove(selector, delete_volume):
    name = resolve_vm(selector)
    paths = removal_targets(name, delete_volume)
    if not paths:
        raise WinlixError(f"VM inexistente: {name}.")
    if qmp(name, "query-status") is not None:
        raise WinlixError(f"Desligue {name} antes de removê-la.")
    print(f"Remoção prevista de {name}:")
    for path in paths:
        print(f"  {path} ({path_bytes(path)} bytes)")
    if not delete_volume:
        print("O disco será movido para winlix/removed.")


def scan_cleanup():
    print("Resíduos encontrados (nenhum arquivo foi apagado):")
    count = 0
    for path in sorted((DATA / "vms").glob("*")):
        if path.is_dir() and not path.is_symlink() and not (path / "windows.qcow2").is_file():
            print(f"  pasta de VM sem disco: {path} ({path_bytes(path)} bytes)")
            count += 1
    for path in sorted((DATA / "removed").glob("*")):
        if path.is_dir() and not path.is_symlink():
            print(f"  arquivo de VM removida: {path} ({path_bytes(path)} bytes)")
            count += 1
    for path in sorted((DATA / "aliases").glob("*")):
        if path.is_symlink() and not (directory(os.readlink(path))).is_dir():
            print(f"  apelido órfão: {path}")
            count += 1
    for path in sorted((DATA / "locks").glob("*.lock")):
        if not directory(path.stem).exists():
            print(f"  lock sem VM: {path}")
            count += 1
    for path in sorted((USER_CONFIG / "vms").glob("*.toml")):
        if not directory(path.stem).exists():
            print(f"  configuração sem VM: {path}")
            count += 1
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or "") / "winlix" if os.environ.get("XDG_RUNTIME_DIR") else None
    if runtime is not None:
        for path in sorted(runtime.glob("*.sock")):
            if not directory(path.stem).exists():
                print(f"  socket sem VM: {path}")
                count += 1
    print(f"Total: {count} resíduo(s).")


def remove_vm(selector, delete_volume):
    with namespace_lock():
        name = resolve_vm(selector)
        folder = directory(name)
        removed = DATA / "removed"
        archives = sorted(path for path in removed.glob(f"{name}-*")
                          if path.is_dir() and not path.is_symlink()
                          and re.fullmatch(rf"{re.escape(name)}-[a-z0-9_]{{8}}", path.name))
        user_config = USER_CONFIG / "vms" / f"{name}.toml"
        aliases = [path for path in (DATA / "aliases").glob("*")
                   if path.is_symlink() and os.readlink(path) == name]
        runtime_socket = monitor_path(name)
        lock_file = DATA / "locks" / f"{name}.lock"
        if not folder.is_dir() and (not delete_volume or not (
            archives or user_config.exists() or aliases or runtime_socket.exists() or lock_file.exists()
        )):
            raise WinlixError(f"VM inexistente: {name}.")
        kept_disk = None
        with locked(name):
            if qmp(name, "query-status") is not None:
                raise WinlixError(f"Desligue {name} antes de removê-la.")
            if delete_volume:
                if folder.is_dir():
                    shutil.rmtree(folder)
                for archive in archives:
                    shutil.rmtree(archive)
            elif folder.is_dir():
                disk = folder / "windows.qcow2"
                if disk.is_file():
                    removed.mkdir(exist_ok=True)
                    archive = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=removed))
                    kept_disk = archive / "windows.qcow2"
                    disk.rename(kept_disk)
                shutil.rmtree(folder)
            for path in aliases:
                path.unlink()
            user_config.unlink(missing_ok=True)
            if runtime_socket != folder / "qmp.sock":
                runtime_socket.unlink(missing_ok=True)
        lock_file.unlink(missing_ok=True)
    print(f"VM removida: {name}.")
    if kept_disk is not None:
        print(f"Volume mantido: {kept_disk}")


def disk_size(disk, force_share=False):
    args = ["qemu-img", "info", "-f", "qcow2", "--output=json"]
    if force_share:
        args.append("-U")
    output = subprocess.check_output([*args, str(disk)], text=True)
    return json.loads(output)["virtual-size"]


def require_disk_capacity(disk, profile):
    if profile is not None:
        minimum = profile["requirements"]["disk_gib"]
        if disk_size(disk) < minimum * 1024**3:
            raise WinlixError(f"O perfil {profile['name']} exige um disco de pelo menos {minimum} GiB.")


def resize_disk(disk, gib):
    current = disk_size(disk)
    requested = gib * 1024**3
    if requested < current:
        raise WinlixError("O tamanho pedido é menor que o disco existente. A redução foi recusada.")
    if requested > current:
        subprocess.run(["qemu-img", "resize", "-f", "qcow2", str(disk), f"{gib}G"], check=True)
        print(f"Disco virtual ampliado para {gib} GiB. A partição do Windows pode precisar ser ampliada separadamente.")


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


def make_media(image, folder, config=None, locale="en-US"):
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
            xml = xml.replace("en-US", locale)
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


def open_viewer(name, path, folder):
    command = ["remote-viewer", "--full-screen", "--auto-resize=always",
               f"spice+unix://{path}"]
    try:
        with (folder / "viewer.log").open("ab") as output:
            viewer = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                      stderr=subprocess.STDOUT, start_new_session=True)
        time.sleep(0.5)
        if viewer.poll() is not None:
            print(f"O visualizador encerrou. Consulte {folder / 'viewer.log'}; a VM permanece ativa.")
    except OSError as error:
        print(f"Não foi possível abrir o virt-viewer: {error}. A VM permanece ativa.")


def launch(name, config, iso, manual=False, locale="en-US", grow_disk=False, profile=None, explicit=()):
    folder = directory(name)
    disk = folder / "windows.qcow2"
    monitor = monitor_path(name)
    with locked(name):
        if qmp(name, "query-status") is not None:
            raise WinlixError(f"{name} já está ativa.")
        log = folder / "qemu.log"
        pid_file = folder / "qemu.pid"
        if iso is not None and disk.exists():
            raise WinlixError(f"Já existe um disco em {disk}. Use start ou outro nome de VM.")
        if iso is None and not disk.is_file():
            raise WinlixError(f"{name} ainda não tem disco. Use install ou import.")
        if iso is None:
            profile = saved_image_profile(folder)
            apply_image_requirements(config, profile, explicit)
            if not grow_disk:
                require_disk_capacity(disk, profile)
        monitor.parent.mkdir(parents=True, exist_ok=True)
        monitor.unlink(missing_ok=True)
        full_spice = config["display"] == "spice" and config["fullscreen"]
        spice_socket = monitor.with_name(f"{name}.spice.sock") if full_spice else None
        if spice_socket is not None:
            spice_socket.unlink(missing_ok=True)
        kvm_available = os.access("/dev/kvm", os.R_OK | os.W_OK)
        acceleration = config["acceleration"]
        if acceleration == "kvm" and not kvm_available:
            raise WinlixError("KVM indisponível para este usuário em /dev/kvm.")
        if acceleration == "auto":
            acceleration = "kvm" if kvm_available else "tcg"
        if config["display"] == "spice" and shutil.which("remote-viewer") is None:
            raise WinlixError("Instale virt-viewer para usar --display spice.")
        if config["display"] == "rdp" and not (shutil.which("xfreerdp") or shutil.which("xfreerdp3")):
            raise WinlixError("Instale freerdp-x11 para usar --display rdp.")
        if config["display"] == "rdp" and shutil.which("zenity") is None:
            raise WinlixError("Instale zenity para solicitar a senha da sessão RDP.")
        display = ("none" if full_spice else "spice-app") if config["display"] == "spice" else (
            "gtk,full-screen=on" if config["display"] == "gtk" and config["fullscreen"] else (
                "none" if config["display"] == "rdp" else config["display"])
        )
        nic = (f"user,model=e1000e,hostfwd=tcp:127.0.0.1:{ssh_port(name, config)}-:22,"
               f"hostfwd=tcp:127.0.0.1:{rdp_port(name, config)}-:3389"
               if config["network"] else "none")
        args = [
            "qemu-system-x86_64", "-name", f"winlix-{name}",
            "-machine", f"q35,accel={acceleration}",
            "-cpu", "host" if acceleration == "kvm" else "max",
            "-m", str(config["ram_mib"]), "-smp", str(config["cpus"]),
            "-rtc", "base=localtime", "-display", display,
            "-vga", "none" if config["display"] == "spice" and config["video"] == "qxl" else "std",
            "-qmp", f"unix:{qemu_value(monitor)},server=on,wait=off",
            "-pidfile", str(pid_file), "-device", "qemu-xhci,id=xhci",
            "-device", "usb-tablet,bus=xhci.0",
            "-nic", nic,
            "-drive", f"file={qemu_value(disk)},if=none,id=hd,format=qcow2,discard=unmap",
            "-device", "ide-hd,drive=hd,bus=ide.0,bootindex=1",
        ]
        if config["display"] == "spice":
            if config["video"] == "qxl":
                args += ["-device", "qxl-vga,vgamem_mb=64,ram_size_mb=128,vram_size_mb=64"]
            if full_spice:
                args += ["-spice", f"unix=on,addr={qemu_value(spice_socket)},disable-ticketing=on"]
            args += ["-device", "virtio-serial-pci", "-chardev", "spicevmc,id=vdagent,name=vdagent",
                     "-device", "virtserialport,chardev=vdagent,name=com.redhat.spice.0"]
        splash = folder / "boot.bmp"
        if splash.is_file():
            args += ["-boot", f"menu=on,splash={qemu_value(splash)},splash-time=2500"]
        if iso is not None:
            args += ["-drive", f"file={qemu_value(iso)},if=none,id=win,media=cdrom,readonly=on",
                     "-device", "ide-cd,drive=win,bus=ide.1,bootindex=2"]
        for index, device in enumerate(dict.fromkeys(i.lower() for i in config["usb_devices"])):
            vendor, product = device.split(":")
            args += ["-device", f"usb-host,bus=xhci.0,vendorid=0x{vendor},productid=0x{product},id=usb{index}"]
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            media = Path(temporary) / "winlix.iso"
            if make_media(media, folder, config if iso is not None and not manual else None, locale):
                args += ["-drive", f"file={qemu_value(media)},if=none,id=tools,media=cdrom,readonly=on",
                         "-device", "ide-cd,drive=tools,bus=ide.2"]
            if iso is not None:
                subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk),
                                f"{config['disk_gib']}G"], check=True)
            elif grow_disk:
                resize_disk(disk, config["disk_gib"])
            try:
                if iso is not None:
                    store_image_profile(folder, profile)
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
                        if full_spice:
                            open_viewer(name, spice_socket, folder)
                        if config["display"] == "rdp":
                            open_rdp_viewer(name, folder)
                        return
                    time.sleep(0.1)
                raise WinlixError(f"O QEMU não confirmou a inicialização. Consulte {log}.")
            except Exception:
                if "process" in locals() and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)
                if iso is not None:
                    disk.unlink(missing_ok=True)
                    (folder / "image-profile.json").unlink(missing_ok=True)
                raise


def add_vm_options(parser):
    parser.add_argument("--ram-mib", type=int, help="RAM em MiB para esta execução")
    parser.add_argument("--cpus", type=int, help="quantidade de vCPUs para esta execução")
    parser.add_argument("--disk-gib", type=int, help="tamanho do disco em GiB, com alteração persistente")
    parser.add_argument("--network", action=argparse.BooleanOptionalAction, help="habilitar ou desabilitar a rede")
    parser.add_argument("--display", choices=("gtk", "spice", "rdp", "none"), help="janela GTK, SPICE, RDP ou sem janela")
    parser.add_argument("--video", choices=("std", "qxl"), help="adaptador de vídeo da VM")
    parser.add_argument("--fullscreen", action=argparse.BooleanOptionalAction,
                        help="abrir o visualizador em tela cheia")
    parser.add_argument("--ssh-port", type=int, help="porta local para o SSH da VM (0 escolhe automaticamente)")
    parser.add_argument("--acceleration", choices=("auto", "kvm", "tcg"), help="aceleração do QEMU")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        prog="winlix",
        usage="winlix COMANDO [VM] [OPÇÕES]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=f"{BANNER}\n\nGerencie máquinas virtuais Windows no Linux com QEMU.",
        epilog="""Comandos por tarefa
  Preparar mídia e discos    iso, install, import, export
  Operar máquinas            start, stop, restart, list, ps, config, remove
  Gerenciar apelidos         alias, unalias
  Acessar Windows            ssh, exec, rdp, share, exchange
  Atualizar o Winlix         update

Exemplos
  winlix iso search
  winlix install bancada --ram-mib 6144 --cpus 4
  winlix start oficina --no-network
  winlix export oficina ~/Downloads/oficina.iso
  winlix remove bancada
  winlix update --check

Para ver as opções de um comando, use winlix COMANDO --help.""",
    )
    version_file = ASSETS / "VERSION"
    if not version_file.is_file():
        version_file = ASSETS.parent / "VERSION"
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {version_file.read_text().strip()}")
    parser.add_argument("--vm", type=valid_name, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="action", required=True, title="Comandos", metavar="COMANDO")
    commands.add_parser("list", help="listar todas as VMs criadas e seus estados")
    commands.add_parser("ps", help="listar somente VMs em funcionamento")
    start = commands.add_parser("start", help="iniciar uma VM já instalada")
    start.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    add_vm_options(start)
    configuration = commands.add_parser("config", help="mostrar a configuração efetiva da VM")
    configuration.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    configuration.add_argument("--network", action=argparse.BooleanOptionalAction,
                               help="salvar rede ligada ou desligada para os próximos boots")
    configuration.add_argument("--display", choices=("gtk", "spice", "rdp", "none"),
                               help="salvar o visualizador para os próximos boots")
    configuration.add_argument("--windows-user", help="salvar o nome da conta local do Windows")
    configuration.add_argument("--video", choices=("std", "qxl"),
                               help="salvar o adaptador de vídeo para os próximos boots")
    configuration.add_argument("--fullscreen", action=argparse.BooleanOptionalAction,
                               help="salvar preferência de tela cheia")
    configuration.add_argument("--ssh-port", type=int, help="salvar porta SSH local (0 escolhe automaticamente)")
    configuration.add_argument("--rdp-port", type=int, help="salvar porta RDP local (0 escolhe automaticamente)")
    doctor = commands.add_parser("doctor", help="verificar KVM, QEMU, disco, rede, perfil e USB da VM")
    doctor.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    alias = commands.add_parser("alias", help="dar um apelido a uma VM com disco instalado")
    alias.add_argument("label", type=valid_name, help="novo apelido")
    alias.add_argument("target", nargs="?", type=valid_name, help="nome da VM")
    unalias = commands.add_parser("unalias", help="remover um apelido")
    unalias.add_argument("label", type=valid_name)
    export = commands.add_parser("export", help="exportar uma ISO inicializável de recuperação da VM desligada")
    export.add_argument("target_or_output", help="nome ou apelido da VM; ou destino com --vm legado")
    export.add_argument("output", nargs="?", help="arquivo .iso de destino (.qcow2 para cópia legada)")
    importer = commands.add_parser("import", help="criar uma VM a partir de uma cópia de um disco QCOW2")
    importer.add_argument("target_or_input", help="nome ou apelido da VM; ou origem com --vm legado")
    importer.add_argument("input_path", nargs="?", help="arquivo .qcow2 de origem")
    importer.add_argument("--image-profile", help="perfil JSON de requisitos da imagem")
    remove = commands.add_parser("remove", help="apagar completamente uma VM desligada e seus resíduos")
    remove.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    remove.add_argument("--dry-run", action="store_true", help="mostrar exatamente os caminhos antes de apagar")
    removal = remove.add_mutually_exclusive_group()
    removal.add_argument("--keep-volume", action="store_true", help="manter o disco para futura importação")
    removal.add_argument("--delete-volume", action="store_true", help="apagar tudo (comportamento padrão)")
    cleanup = commands.add_parser("cleanup", help="inspecionar arquivos residuais do Winlix")
    cleanup.add_argument("--scan", action="store_true", help="listar resíduos sem apagar nada")
    update = commands.add_parser("update", help="consultar e instalar a versão mais recente do Winlix")
    update.add_argument("--check", action="store_true", help="consultar sem instalar")
    share = commands.add_parser("share", help="criar e mostrar a pasta do CD compartilhado")
    share.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    exchange = commands.add_parser("exchange", help="transferir arquivos entre a VM e o host")
    exchange.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    exchange.add_argument("--port", type=int, default=8000)
    ssh = commands.add_parser("ssh", help="abrir um terminal SSH na VM Windows")
    ssh.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    ssh.add_argument("--user", help="usuário local do Windows")
    ssh.add_argument("--port", type=int, help="porta SSH local, se foi alterada ao iniciar a VM")
    ssh.add_argument("--prepare", action="store_true", help="preparar ativação do OpenSSH Server no CD compartilhado")
    rdp = commands.add_parser("rdp", help="abrir Windows com resolução dinâmica via RDP")
    rdp.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    rdp.add_argument("--user", help="usuário local do Windows")
    rdp.add_argument("--port", type=int, help="porta RDP local, se foi alterada ao iniciar a VM")
    rdp.add_argument("--scale", type=int, help="escala de interface em porcentagem, detectada se omitida")
    rdp.add_argument("--windowed", action="store_true", help="abrir em janela em vez de tela cheia")
    rdp.add_argument("--prepare", action="store_true", help="preparar ativação do RDP no CD compartilhado")
    remote_exec = commands.add_parser("exec", help="executar PowerShell ou um script .ps1 via SSH")
    remote_exec.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    remote_exec.add_argument("--user", help="usuário local do Windows")
    remote_exec.add_argument("--port", type=int, help="porta SSH local, se foi alterada ao iniciar a VM")
    execution = remote_exec.add_mutually_exclusive_group(required=True)
    execution.add_argument("--command", help="comando PowerShell a executar")
    execution.add_argument("--script", type=Path, help="script .ps1 do host a executar na VM")
    catalog = commands.add_parser("iso", help="pesquisar e baixar ISOs oficiais compatíveis")
    catalog_actions = catalog.add_subparsers(dest="iso_action", required=True)
    search = catalog_actions.add_parser("search", help="consultar o catálogo atual da Microsoft")
    search.add_argument("query", nargs="*", help="palavras para filtrar o resultado")
    download = catalog_actions.add_parser("download", help="baixar uma ISO compatível")
    download.add_argument("locale", nargs="?", choices=("en-us", "pt-br"))
    download.add_argument("--refresh", action="store_true", help="atualizar a ISO em cache")
    install = commands.add_parser("install", help="baixar a ISO oficial e instalar o Windows")
    install.add_argument("target_or_iso", nargs="?", help="nome da VM ou caminho da ISO para a VM padrão")
    install.add_argument("iso_path", nargs="?", help="caminho da ISO quando o nome da VM foi informado")
    install.add_argument("--iso", help="caminho da ISO oficial do Windows")
    install.add_argument("--locale", choices=("en-us", "pt-br"), help="idioma da mídia e da instalação")
    install.add_argument("--manual", action="store_true", help="usar o instalador interativo")
    install.add_argument("--image-profile", help="perfil JSON de requisitos da imagem")
    add_vm_options(install)
    stop = commands.add_parser("stop", help="solicitar o desligamento via ACPI")
    stop.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    stop.add_argument("--force", action="store_true", help="desligar abruptamente pelo QEMU")
    stop.add_argument("--timeout", type=int, default=60, help="tempo de espera em segundos")
    restart = commands.add_parser("restart", help="desligar e iniciar novamente uma VM")
    restart.add_argument("target", nargs="?", type=valid_name, help="nome ou apelido")
    restart.add_argument("--force", action="store_true", help="desligar abruptamente antes de reiniciar")
    restart.add_argument("--timeout", type=int, default=60, help="tempo para o desligamento normal")
    add_vm_options(restart)
    arguments = parser.parse_args()
    target = getattr(arguments, "target", None)
    if arguments.action == "install" and arguments.target_or_iso:
        if arguments.iso_path:
            try:
                target = valid_name(arguments.target_or_iso)
            except argparse.ArgumentTypeError as error:
                parser.error(str(error))
            if arguments.iso:
                parser.error("Informe a ISO por caminho posicional ou --iso, não ambos.")
            arguments.iso = arguments.iso_path
        elif arguments.target_or_iso.lower().endswith(".iso"):
            if arguments.iso:
                parser.error("Informe a ISO por caminho posicional ou --iso, não ambos.")
            arguments.iso = arguments.target_or_iso
        else:
            try:
                target = valid_name(arguments.target_or_iso)
            except argparse.ArgumentTypeError as error:
                parser.error(str(error))
    if arguments.action in ("export", "import"):
        second = getattr(arguments, "output", None) if arguments.action == "export" else arguments.input_path
        first = arguments.target_or_output if arguments.action == "export" else arguments.target_or_input
        if second is None:
            if not arguments.vm:
                parser.error(f"Informe VM e arquivo em 'winlix {arguments.action} VM ARQUIVO'.")
            if arguments.action == "export":
                arguments.output = first
            else:
                arguments.input_path = first
        else:
            try:
                target = valid_name(first)
            except argparse.ArgumentTypeError as error:
                parser.error(str(error))
            if arguments.vm:
                parser.error("Informe o nome da VM em uma única posição.")
    if target and arguments.vm:
        parser.error("Informe o nome da VM em uma única posição.")
    selector = target or arguments.vm or "default"
    if arguments.action in ("stop", "restart") and target is None and arguments.vm is None:
        current = resolve_vm("default")
        if qmp(current, "query-status") is None and not process_active(current):
            active = active_vm_names()
            if len(active) == 1:
                selector = active[0]
                print(f"VM ativa encontrada: {selector}.")
            elif len(active) > 1:
                parser.error(f"Há várias VMs ativas; informe o nome em winlix {arguments.action} VM.")
            elif not directory(current).is_dir():
                print("Nenhuma VM ativa do Winlix.")
                return
    if arguments.action in ("list", "ps"):
        list_vms(active_only=arguments.action == "ps")
        return
    if arguments.action == "cleanup":
        if not arguments.scan:
            parser.error("Use winlix cleanup --scan.")
        scan_cleanup()
        return
    if arguments.action == "doctor":
        if not doctor_vm(resolve_vm(selector)):
            sys.exit(1)
        return
    if arguments.action in ("alias", "unalias"):
        manage_alias(arguments.label, selector, remove=arguments.action == "unalias")
        return
    if arguments.action == "remove":
        if arguments.dry_run:
            preview_remove(selector, not arguments.keep_volume)
        else:
            remove_vm(selector, not arguments.keep_volume)
        return
    if arguments.action == "update":
        load_module("updater").update(version_file.read_text().strip(), arguments.check)
        return
    if arguments.action == "iso" and arguments.iso_action == "search":
        load_module("iso_catalog").search(arguments.query)
        return

    with namespace_lock():
        name = resolve_vm(selector)
        if arguments.action in ("install", "import", "share", "exchange"):
            directory(name).mkdir(parents=True, exist_ok=True)
    if arguments.action == "stop":
        if arguments.timeout < 1:
            parser.error("--timeout deve ser positivo.")
        stop_vm(name, arguments.force, arguments.timeout)
    elif arguments.action == "restart":
        if arguments.timeout < 1:
            parser.error("--timeout deve ser positivo.")
        overrides = {
            key: value for key in ("ram_mib", "cpus", "disk_gib", "network", "display", "video",
                              "fullscreen", "ssh_port", "acceleration")
            if (value := getattr(arguments, key, None)) is not None
        }
        config = read_config(name, overrides)
        stop_vm(name, arguments.force, arguments.timeout)
        launch(name, config, None, grow_disk=arguments.disk_gib is not None, explicit=overrides)
    elif arguments.action == "export":
        if Path(arguments.output).suffix.lower() == ".qcow2":
            export_disk(name, arguments.output)
        else:
            load_module("recovery").export_iso(name, arguments.output, directory(name), locked, qmp)
    elif arguments.action == "import":
        import_disk(name, arguments.input_path, load_image_profile(arguments.image_profile, "qcow2"))
    elif arguments.action == "exchange":
        if not 0 <= arguments.port <= 65535:
            parser.error("--port deve estar entre 0 e 65535.")
        load_module("exchange").serve(directory(name) / "exchange", arguments.port)
    elif arguments.action == "share":
        shared = directory(name) / "shared"
        shared.mkdir(parents=True, exist_ok=True)
        print(shared)
    elif arguments.action == "ssh":
        if arguments.prepare:
            prepare_ssh(name)
        else:
            run_ssh(name, read_config(name), arguments.user, arguments.port)
    elif arguments.action == "rdp":
        if arguments.prepare:
            prepare_rdp(name)
        else:
            run_rdp(name, read_config(name), arguments.user, arguments.port,
                    arguments.scale, arguments.windowed)
    elif arguments.action == "exec":
        run_ssh(name, read_config(name), arguments.user, arguments.port,
                arguments.command, arguments.script)
    else:
        overrides = {
            key: value for key in ("ram_mib", "cpus", "disk_gib", "network", "display", "video",
                              "fullscreen", "ssh_port", "acceleration")
            if (value := getattr(arguments, key, None)) is not None
        }
        config = read_config(name, overrides)
        if arguments.action == "config":
            if (arguments.network is not None or arguments.display is not None or arguments.video is not None
                    or arguments.fullscreen is not None or arguments.ssh_port is not None
                    or arguments.rdp_port is not None or arguments.windows_user is not None):
                if not (directory(name) / "windows.qcow2").is_file():
                    raise WinlixError(f"VM inexistente ou sem disco: {name}.")
                if arguments.network is not None:
                    set_vm_network(name, arguments.network)
                if arguments.display is not None:
                    set_vm_setting(name, "display", json.dumps(arguments.display))
                    print(f"Visualizador de {name}: {arguments.display}.")
                if arguments.video is not None:
                    set_vm_setting(name, "video", json.dumps(arguments.video))
                    print(f"Vídeo de {name}: {arguments.video}.")
                if arguments.fullscreen is not None:
                    set_vm_setting(name, "fullscreen", "true" if arguments.fullscreen else "false")
                    print(f"Tela cheia de {name}: {'ligada' if arguments.fullscreen else 'desligada'}.")
                if arguments.ssh_port is not None:
                    if not 0 <= arguments.ssh_port <= 65535:
                        parser.error("--ssh-port deve estar entre 0 e 65535.")
                    set_vm_setting(name, "ssh_port", str(arguments.ssh_port))
                    print(f"Porta SSH de {name}: {arguments.ssh_port or 'automática'}.")
                if arguments.rdp_port is not None:
                    if not 0 <= arguments.rdp_port <= 65535:
                        parser.error("--rdp-port deve estar entre 0 e 65535.")
                    set_vm_setting(name, "rdp_port", str(arguments.rdp_port))
                    print(f"Porta RDP de {name}: {arguments.rdp_port or 'automática'}.")
                if arguments.windows_user is not None:
                    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", arguments.windows_user):
                        parser.error("--windows-user deve ser um nome de conta Windows válido.")
                    set_vm_setting(name, "windows_user", json.dumps(arguments.windows_user))
                    print(f"Usuário Windows de {name}: {arguments.windows_user}.")
                config = read_config(name)
            profile = saved_image_profile(directory(name))
            apply_image_requirements(config, profile)
            print(json.dumps({"vm": name, "sources": [str(path) for path in config_paths(name) if path.is_file()],
                              "settings": config, "image_profile": profile}, indent=2, ensure_ascii=False))
            return
        if arguments.action == "start":
            launch(name, config, None, grow_disk=arguments.disk_gib is not None, explicit=overrides)
            return
        catalog = load_module("iso_catalog")
        locale = arguments.locale or config["iso_locale"]
        if locale not in catalog.EDITIONS:
            raise WinlixError("iso_locale deve ser en-us ou pt-br.")
        if arguments.action == "iso":
            print(catalog.download(DATA / "iso", locale, arguments.refresh))
            return
        if (directory(name) / "windows.qcow2").exists():
            raise WinlixError(f"{name} já tem um disco. Use start ou escolha outro nome de VM.")
        profile = load_image_profile(arguments.image_profile, "iso")
        apply_image_requirements(config, profile, overrides)
        if not arguments.manual and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,19}", config["windows_user"]):
            raise WinlixError("windows_user deve ter até 20 letras ASCII, números, hífen ou sublinhado.")
        iso = arguments.iso or config["iso"]
        if iso:
            image = Path(iso).expanduser().resolve()
            if image.suffix.lower() != ".iso" or not image.is_file() or not catalog.is_iso(image):
                raise WinlixError("Informe uma ISO completa com winlix install [VM] /caminho/windows.iso.")
        else:
            image = catalog.download(DATA / "iso", locale)
        launch(name, config, image, arguments.manual, catalog.EDITIONS[locale][2],
               profile=profile, explicit=overrides)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "_rdp-viewer":
            rdp_viewer_worker(valid_name(sys.argv[2]))
        else:
            main()
    except (WinlixError, OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            argparse.ArgumentTypeError) as error:
        sys.exit(f"winlix: {error}")
