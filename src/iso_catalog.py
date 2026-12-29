"""Catálogo restrito às mídias do Windows compatíveis com o instalador."""
import fcntl
import os
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

CATALOG = "https://www.microsoft.com/en-us/evalcenter/download-windows-11-enterprise"
PRODUCT = "Windows 11 Enterprise LTSC 2024 Evaluation x64"
EDITIONS = {
    "en-us": ("2289029", "English (United States)", "en-US"),
    "pt-br": ("2289301", "Português (Brasil)", "pt-BR"),
}


class OfficialLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        url = urlsplit(dict(attrs).get("href") or "")
        if url.scheme == "https" and url.netloc == "go.microsoft.com" and url.path.rstrip("/") == "/fwlink":
            parameters = {key.casefold(): value for key, value in parse_qs(url.query).items()}
            ids = parameters.get("linkid", [])
            if len(ids) == 1:
                self.links[ids[0]] = url.geturl()


def available():
    try:
        with urlopen(CATALOG, timeout=15) as response:
            document = response.read(2 * 1024**2 + 1)
    except OSError as error:
        raise ValueError(f"Não foi possível consultar o catálogo da Microsoft: {error}") from error
    if len(document) > 2 * 1024**2:
        raise ValueError("O catálogo da Microsoft excedeu o tamanho esperado.")
    parser = OfficialLinks()
    parser.feed(document.decode("utf-8", errors="replace"))
    return {
        locale: parser.links[link_id]
        for locale, (link_id, _, _) in EDITIONS.items()
        if link_id in parser.links
    }


def search(query):
    terms = " ".join(query).casefold().split()
    found = False
    for locale in available():
        label = f"{locale}\t{PRODUCT}\t{EDITIONS[locale][1]}"
        if all(term in label.casefold() for term in terms):
            print(label)
            found = True
    if not found:
        print("Nenhuma ISO compatível encontrada no catálogo da Microsoft.")


def is_iso(path):
    with path.open("rb") as image:
        image.seek(16 * 2048)
        headers = image.read(16 * 2048)
        size = os.fstat(image.fileno()).st_size
    for offset in range(0, len(headers), 2048):
        descriptor = headers[offset:offset + 2048]
        if len(descriptor) == 2048 and descriptor[:7] == b"\x01CD001\x01":
            blocks = int.from_bytes(descriptor[80:84], "little")
            block_size = int.from_bytes(descriptor[128:130], "little")
            return 16 < blocks and block_size == 2048 and blocks * block_size <= size
    return False


def download(folder, locale, refresh=False):
    folder.mkdir(parents=True, exist_ok=True)
    image = folder / f"windows11-ltsc-2024-eval-x64-{locale}.iso"
    with (folder / f"{locale}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not refresh and image.is_file() and is_iso(image):
            return image
        url = available().get(locale)
        if url is None:
            raise ValueError(f"O catálogo da Microsoft não publicou a ISO {locale} esperada. Use --iso com uma ISO local.")
        print(f"Baixando {PRODUCT} ({locale}) da Microsoft…", flush=True)
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            pending = Path(temporary) / "windows.iso.part"
            subprocess.run(
                ["curl", "-q", "--fail", "--location", "--proto", "=https", "--proto-redir", "=https",
                 "--connect-timeout", "20", "--retry", "3", "--output", str(pending), "--", url],
                check=True,
            )
            if not is_iso(pending):
                raise ValueError("A Microsoft retornou uma mídia incompleta ou fora do formato ISO esperado.")
            os.replace(pending, image)
    return image
