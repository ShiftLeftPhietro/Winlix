"""Atualiza o pacote Winlix a partir da publicação oficial do projeto."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

PUBLISHED = "https://raw.githubusercontent.com/ShiftLeftPhietro/Winlix/packages"
MANIFEST = "https://api.github.com/repos/ShiftLeftPhietro/Winlix/contents/update.json?ref=packages"


def latest():
    try:
        request = Request(MANIFEST, headers={"Accept": "application/vnd.github.raw+json"})
        with urlopen(request, timeout=15) as response:
            data = response.read(8193)
    except OSError as error:
        raise ValueError(f"Não foi possível consultar a atualização do Winlix: {error}") from error
    if len(data) > 8192:
        raise ValueError("O manifesto de atualização excedeu o tamanho esperado.")
    manifest = json.loads(data)
    if not isinstance(manifest, dict):
        raise ValueError("O manifesto de atualização não é válido.")
    version = manifest.get("version", "")
    checksum = manifest.get("sha256", "")
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("O manifesto não contém uma versão válida.")
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("O manifesto não contém um SHA-256 válido.")
    return version, checksum


def update(installed_version, check_only):
    version, checksum = latest()
    comparison = subprocess.run(["dpkg", "--compare-versions", installed_version, "lt", version])
    if comparison.returncode == 1:
        print(f"Winlix {installed_version} já está atualizado.")
        return
    comparison.check_returncode()
    print(f"Winlix {version} disponível. Versão atual: {installed_version}.", flush=True)
    if check_only:
        return
    architecture = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    if architecture != "amd64":
        raise ValueError(f"A atualização em pacote Debian está disponível para amd64. Arquitetura local: {architecture}.")
    with tempfile.TemporaryDirectory(prefix="winlix-update-") as temporary:
        folder = Path(temporary)
        package = folder / f"winlix_{version}_amd64.deb"
        subprocess.run(["curl", "-q", "--fail", "--location", "--proto", "=https",
                        "--proto-redir", "=https", "--connect-timeout", "20", "--retry", "3",
                        "--output", str(package), "--", f"{PUBLISHED}/{package.name}"], check=True)
        with package.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                raise ValueError("Falha na verificação do SHA-256. O pacote foi descartado.")
        values = subprocess.check_output(
            ["dpkg-deb", "--show", "--showformat=${Package}\\n${Version}\\n${Architecture}\\n",
             str(package)], text=True,
        ).splitlines()
        if values != ["winlix", version, architecture]:
            raise ValueError("Os metadados do pacote não correspondem à atualização esperada.")
        folder.chmod(0o755)
        package.chmod(0o644)
        command = ["apt-get", "install", str(package)]
        if os.geteuid() != 0:
            command.insert(0, "sudo")
        subprocess.run(command, check=True)
