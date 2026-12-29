"""Transferência de arquivos entre a rede de usuário do QEMU e o host."""
import html
import os
import secrets
import shutil
import stat
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

MAX_UPLOAD = 256 * 1024**2


def serve(folder, port):
    folder.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    prefix = f"/{token}/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def filename(self, action):
            start = prefix + action + "/"
            if self.path.startswith(start):
                name = unquote(self.path[len(start):])
                if name not in ("", ".", "..") and all(
                    char not in "/\\" and ord(char) >= 32 and ord(char) != 127 for char in name
                ) and not name.startswith("."):
                    return name
            return None

        def reply(self, status, content, kind="text/plain; charset=utf-8"):
            body = content.encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == prefix:
                rows = "\n".join(
                    f'<li><a href="files/{quote(path.name)}" download>{html.escape(path.name)}</a></li>'
                    for path in sorted(folder.iterdir())
                    if not path.name.startswith(".") and not path.is_symlink() and path.is_file()
                )
                self.reply(200, """<!doctype html><meta charset="utf-8"><title>Winlix</title>
<h1>Transferência de arquivos Winlix</h1><input type="file" id="picker" multiple>
<p id="status"></p><ul>""" + rows + """</ul>
<script>
picker.onchange = async () => {
  for (const file of picker.files) {
    const response = await fetch('upload/' + encodeURIComponent(file.name), {method: 'PUT', body: file});
    if (!response.ok) { document.getElementById('status').textContent = 'Falha: ' + file.name; return; }
  }
  location.reload();
};
</script>""", "text/html; charset=utf-8")
                return
            name = self.filename("files")
            if name is None:
                self.send_error(404)
                return
            try:
                fd = os.open(folder / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                self.send_error(404)
                return
            with os.fdopen(fd, "rb") as stream:
                details = os.fstat(stream.fileno())
                if not stat.S_ISREG(details.st_mode):
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
                self.send_header("Content-Length", str(details.st_size))
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile)

        def do_PUT(self):
            name = self.filename("upload")
            if name is None:
                self.send_error(404)
                return
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or len(length) > 9 or int(length) > MAX_UPLOAD:
                self.send_error(413)
                return
            remaining = int(length)
            self.connection.settimeout(15)
            with tempfile.NamedTemporaryFile(dir=folder, prefix=".upload-") as stream:
                while remaining:
                    data = self.rfile.read(min(remaining, 65536))
                    if not data:
                        self.send_error(400)
                        return
                    stream.write(data)
                    remaining -= len(data)
                stream.flush()
                try:
                    os.link(stream.name, folder / name)
                except FileExistsError:
                    self.send_error(409)
                    return
            self.reply(201, "Arquivo recebido.")

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Pasta no Linux: {folder}\nAbra no Windows: http://10.0.2.2:{server.server_port}{prefix}",
              flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
