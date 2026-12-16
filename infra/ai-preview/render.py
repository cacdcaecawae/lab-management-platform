"""Only accessible to the backend on an internal network. One bounded job at a time, no persistent state."""
import os
import signal
import subprocess
import tempfile
import time
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
from pathlib import Path

MB = 1024 * 1024
MAX_PAGES = 12


def convert(root, suffix, data):
    started = time.monotonic()
    # Office auto-detects other formats. Accept only the requested document family.
    if suffix == "docx":
        with zipfile.ZipFile(BytesIO(data)) as z:
            if ("word/document.xml" not in z.namelist() or len(z.infolist()) > 4096
                    or sum(entry.file_size for entry in z.infolist()) > 64 * MB):
                raise ValueError
    elif suffix == "doc":
        if not data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
            raise ValueError
    elif not data.startswith(b"%PDF-"):
        raise ValueError
    source = root / f"source.{suffix}"
    source.write_bytes(data)

    def run(*args):
        with subprocess.Popen(
            args, cwd=root, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env={"HOME": str(root), "PATH": os.defpath, "LANG": "C.UTF-8"},
        ) as proc:
            try:
                if proc.wait(timeout=max(.1, 35 - (time.monotonic() - started))):
                    raise ValueError
            except subprocess.TimeoutExpired:
                # The soffice launcher has child processes.
                os.killpg(proc.pid, signal.SIGKILL)
                raise

    if suffix != "pdf":
        run("soffice", "--headless", "--norestore", "--convert-to", "pdf", "--outdir", root, source)
    pdf = root / "source.pdf"
    if pdf.stat().st_size > 32 * MB:
        raise ValueError
    run("pdftotext", "-layout", "-enc", "UTF-8", pdf, "text")
    if (root / "text").stat().st_size > 2 * MB:
        raise ValueError
    run("pdftoppm", "-jpeg", "-jpegopt", "quality=82", "-scale-to", "1320", "-l", str(MAX_PAGES), pdf, "page")
    pages = sorted(root.glob("page-*.jpg"), key=lambda p: int(p.stem.split("-")[-1]))
    if not pages or sum(p.stat().st_size for p in pages) > 10 * MB:
        raise ValueError
    bundle = root / "preview.zip"
    with zipfile.ZipFile(bundle, "w") as out:
        out.write(root / "text", "text")
        for i, page in enumerate(pages, 1):
            out.write(page, f"{i}.jpg")
    return bundle.read_bytes()


class Render(BaseHTTPRequestHandler):
    timeout = 10

    def do_POST(self):
        length = self.headers.get("Content-Length", "")
        if self.path not in ("/pdf", "/doc", "/docx") or not length.isdigit() or not 0 < int(length) <= 8 * MB:
            self.send_error(400)
            return
        data = self.rfile.read(int(length))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = convert(Path(tmp), self.path[1:], data)
        except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError):
            self.send_error(422)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


if __name__ == "__main__":
    HTTPServer(("", 8090), Render).serve_forever()
