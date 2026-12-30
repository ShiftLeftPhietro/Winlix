"""Cria uma mídia de recuperação Linux para uma VM Winlix desligada."""

import gzip
import hashlib
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path


MODULES = (
    "loop", "sr_mod", "cdrom", "isofs", "nls_cp437", "nls_iso8859-1",
    "virtio_pci", "virtio_blk", "virtio_scsi", "ahci", "ata_piix", "sd_mod",
    "nvme", "xhci_pci", "ehci_pci", "usb_storage", "uas", "usbhid",
    "ext4", "btrfs", "xfs", "vfat", "fat", "exfat", "ntfs3", "fuse", "dm_mod",
)

INIT = r'''#!/bin/sh
export PATH=/bin:/sbin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /run /media/iso /media/target
echo /sbin/mdev > /proc/sys/kernel/hotplug
mdev -s
for module in MODULE_LIST; do modprobe "$module" 2>/dev/null || true; done
mdev -s
for cd in /dev/sr[0-9]*; do
    [ -b "$cd" ] || continue
    mount -t iso9660 -o ro "$cd" /media/iso 2>/dev/null && break
done
if [ ! -f /media/iso/winlix/manifest.sha256 ]; then
    echo 'Midia Winlix nao encontrada. Iniciando shell de diagnostico.'
    exec sh
fi
echo 'Winlix: verificando os arquivos da VM...'
cd /media/iso/winlix || exec sh
sha256sum -c manifest.sha256 || { echo 'Falha na integridade da midia.'; exec sh; }
echo 'Particoes disponiveis:'
cat /proc/partitions
printf 'Particao Linux de destino (ex.: /dev/sda2): '
read -r partition
if [ ! -b "$partition" ] || ! mount -o rw "$partition" /media/target; then
    echo 'Nao foi possivel montar a particao. Iniciando shell.'
    exec sh
fi
printf 'Caminho da pasta pessoal nessa particao (ex.: home/usuario): '
read -r relative_home
case "$relative_home" in
    ''|/*|*..*) echo 'Caminho invalido.'; exec sh ;;
esac
home=/media/target/$relative_home
if [ ! -d "$home" ]; then echo 'Pasta pessoal inexistente.'; exec sh; fi
name=VM_NAME
destination="$home/.local/share/winlix/vms/$name"
if [ -e "$destination" ]; then echo 'A VM ja existe no destino.'; exec sh; fi
printf 'Restaurar %s em %s? Digite SIM: ' "$name" "$destination"
read -r confirmation
if [ "$confirmation" != SIM ]; then echo 'Cancelado.'; exec sh; fi
umask 077
mkdir -p "$destination"
if ! cat disk.part-* > "$destination/windows.qcow2"; then
    rm -f "$destination/windows.qcow2"
    echo 'Falha ao copiar o disco.'
    exec sh
fi
tar -xzf vm-files.tar.gz -C "$destination" || exec sh
checksum=$(cat disk.sha256)
actual=$(sha256sum "$destination/windows.qcow2")
if [ "${actual%% *}" != "$checksum" ]; then
    echo 'O disco restaurado nao passou na verificacao SHA-256.'
    exec sh
fi
config_dir="$home/.config/winlix/vms"
if [ -f vm.toml ]; then
    mkdir -p "$config_dir"
    if [ ! -e "$config_dir/$name.toml" ]; then cp vm.toml "$config_dir/$name.toml"; fi
fi
owner=$(stat -c %u:%g "$home")
chown -R "$owner" "$destination"
if [ -f "$config_dir/$name.toml" ]; then chown "$owner" "$config_dir/$name.toml"; fi
sync
echo "VM restaurada. Inicie no Linux com: winlix start $name"
echo 'Instale o Winlix no computador de destino, se necessario.'
exec sh
'''


def _run(*args, **kwargs):
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def _kernel(stage, version):
    """Usa kernel local legível ou extrai o pacote oficial da versão instalada."""
    source = Path(os.environ.get("WINLIX_RECOVERY_KERNEL") or Path("/boot") / f"vmlinuz-{version}")
    if os.access(source, os.R_OK):
        shutil.copyfile(source, stage / "vmlinuz")
        return
    _run("apt-get", "download", f"linux-image-{version}", cwd=stage)
    packages = list(stage.glob("linux-image-*.deb"))
    if len(packages) != 1:
        raise RuntimeError("Não foi possível obter o kernel Linux para a ISO.")
    extracted = stage / "kernel-package"
    _run("dpkg-deb", "-x", packages[0], extracted)
    candidates = list(extracted.rglob(f"vmlinuz-{version}"))
    if len(candidates) != 1:
        raise RuntimeError("O pacote do kernel não contém o arquivo vmlinuz esperado.")
    shutil.copyfile(candidates[0], stage / "vmlinuz")
    shutil.rmtree(extracted)
    packages[0].unlink()


def _initramfs(stage, version, name):
    root = stage / "initroot"
    for path in ("bin", "sbin", "proc", "sys", "dev", "lib/modules", "run"):
        (root / path).mkdir(parents=True, exist_ok=True)
    busybox = shutil.which("busybox")
    if not busybox:
        raise RuntimeError("Instale busybox-static para exportar a ISO.")
    shutil.copyfile(busybox, root / "bin/busybox")
    (root / "bin/busybox").chmod(0o755)
    for applet in ("sh", "mount", "mkdir", "cat", "sha256sum", "tar", "stat", "chown", "cp", "rm", "sync", "ls"):
        (root / "bin" / applet).symlink_to("busybox")
    for applet in ("mdev", "modprobe"):
        (root / "sbin" / applet).symlink_to("../bin/busybox")
    module_root = Path("/lib/modules") / version
    if not module_root.is_dir():
        raise RuntimeError(f"Módulos do kernel ausentes: {module_root}")
    target_modules = root / "lib/modules" / version
    target_modules.mkdir()
    for filename in ("modules.dep", "modules.alias", "modules.builtin", "modules.order", "modules.softdep"):
        source = module_root / filename
        if source.is_file():
            shutil.copyfile(source, target_modules / filename)
    for module in MODULES:
        result = subprocess.run(["modprobe", "--show-depends", "--set-version", version, module],
                                text=True, capture_output=True)
        if result.returncode:
            continue
        for line in result.stdout.splitlines():
            if not line.startswith("insmod "):
                continue
            source = Path(line[7:].strip())
            relative = source.relative_to(module_root)
            destination = target_modules / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                shutil.copyfile(source, destination)
    init = root / "init"
    init.write_text(INIT.replace("MODULE_LIST", " ".join(MODULES)).replace("VM_NAME", name))
    init.chmod(0o755)
    paths = ["."] + [str(path.relative_to(root)) for path in sorted(root.rglob("*"))]
    with (stage / "initramfs.gz").open("wb") as output:
        cpio = subprocess.Popen(["cpio", "--create", "--format=newc", "--null", "--quiet"],
                                cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        payload, _ = cpio.communicate("\0".join(paths).encode() + b"\0")
        if cpio.returncode:
            raise RuntimeError("Falha ao criar initramfs.")
        with gzip.GzipFile(fileobj=output, mode="wb", compresslevel=6) as stream:
            stream.write(payload)
    shutil.rmtree(root)


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def export_iso(name, output, folder, locked, qmp):
    destination = Path(output).expanduser().absolute()
    if destination.suffix.lower() != ".iso":
        raise RuntimeError("A saída da exportação deve terminar em .iso ou .qcow2.")
    if destination.exists() or destination.is_symlink():
        raise RuntimeError(f"O destino já existe: {destination}")
    disk = folder / "windows.qcow2"
    if not disk.is_file():
        raise RuntimeError(f"{name} ainda não tem disco para exportar.")
    for tool in ("grub-mkrescue", "xorriso", "mformat", "cpio", "qemu-img", "modprobe"):
        if not shutil.which(tool):
            raise RuntimeError(f"Instale {tool} para exportar uma ISO inicializável.")
    version = os.uname().release
    with locked(name):
        if qmp(name, "query-status") is not None:
            raise RuntimeError(f"Desligue {name} antes de exportar a ISO.")
        with tempfile.TemporaryDirectory(prefix="winlix-export-", dir=destination.parent) as temporary:
            stage = Path(temporary)
            contents = stage / "iso"
            payload = contents / "winlix"
            payload.mkdir(parents=True)
            _kernel(stage, version)
            _initramfs(stage, version, name)
            shutil.copyfile(stage / "vmlinuz", contents / "vmlinuz")
            shutil.copyfile(stage / "initramfs.gz", contents / "initramfs.gz")
            grub = contents / "boot/grub"
            grub.mkdir(parents=True)
            (grub / "grub.cfg").write_text(
                f"set timeout=10\nmenuentry 'Restaurar VM {name}' {{\n"
                "  linux /vmlinuz console=tty0\n  initrd /initramfs.gz\n}\n"
                f"menuentry 'Restaurar VM {name} (serial)' {{\n"
                "  linux /vmlinuz console=ttyS0\n  initrd /initramfs.gz\n}\n"
            )
            compressed = stage / "windows.qcow2"
            _run("qemu-img", "convert", "-p", "-f", "qcow2", "-O", "qcow2", "-c", disk, compressed)
            _run("qemu-img", "check", "-f", "qcow2", compressed)
            (payload / "disk.sha256").write_text(_sha256(compressed) + "\n")
            _run("split", "-b", "1900m", "-d", "-a", "3", compressed, payload / "disk.part-")
            compressed.unlink()
            with tarfile.open(payload / "vm-files.tar.gz", "w:gz") as archive:
                for item in folder.iterdir():
                    if item.name in {"windows.qcow2", "qemu.pid", "qemu.log", "qmp.sock"}:
                        continue
                    archive.add(item, arcname=item.name, recursive=True)
            config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "winlix/vms" / f"{name}.toml"
            if config.is_file():
                shutil.copyfile(config, payload / "vm.toml")
            (payload / "manifest.sha256").write_text("".join(
                f"{_sha256(path)}  {path.name}\n" for path in sorted(payload.iterdir())
                if path.name != "manifest.sha256"
            ))
            pending = stage / "pending.iso"
            _run("grub-mkrescue", "-o", pending, "-iso-level", "3", contents)
            os.link(pending, destination)
    print(destination)
