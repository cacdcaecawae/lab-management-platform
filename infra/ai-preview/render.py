"""Only accessible to the backend on an internal network. One bounded job at a time, no persistent state.

/pdf /doc /docx   a chat attachment -> its text and the first pages as pictures
/pptx /ppt        the slides of a weekly report -> pictures, one for the lists and this week's topics
/list             a 7z or rar package -> its table of contents
/extract?name=    a 7z or rar package -> one file of it
A refused file is a 422 with the reason as one word; anything else that fails may work another time."""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
import zlib
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Lock, Timer
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

MB = 1024 * 1024
MAX_PAGES = 12
MAX_SLIDES = 60
DECK_LIMIT = 50 * MB
PACKAGE_LIMIT = 1024 * MB
# Slides and packages are worked on here: a disk volume of this container alone. /tmp is memory.
SCRATCH = Path(os.environ.get("SCRATCH", "/scratch"))
# 900 MB for everything: a conversion or an extraction at a time, and beside it at most one table of contents.
WORK, LISTING = Lock(), Lock()
OLE = bytes.fromhex("D0CF11E0A1B11AE1")


class Refused(ValueError):
    """The file is at fault; str() is the reason the backend gets."""


class Busy(Exception):
    pass


def runner(root, seconds):
    deadline = time.monotonic() + seconds

    def run(*args):
        with subprocess.Popen(
            args, cwd=root, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, env={"HOME": str(root), "PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8"},
        ) as proc:
            try:
                if proc.wait(timeout=max(.1, deadline - time.monotonic())):
                    raise ValueError
            except subprocess.TimeoutExpired:
                # The soffice launcher has child processes.
                os.killpg(proc.pid, signal.SIGKILL)
                raise

    return run


def to_pdf(run, root, source):
    run("soffice", "--headless", "--norestore", "--convert-to", "pdf", "--outdir", root, source)
    return source.with_suffix(".pdf")


def pictures(root, name):
    return sorted(root.glob(f"{name}-*.jpg"), key=lambda p: int(p.stem.split("-")[-1]))


def check_office(data, part, entries, size):
    with zipfile.ZipFile(BytesIO(data)) as z:
        found = z.infolist()
        if (part not in z.namelist() or len(found) > entries or sum(entry.file_size for entry in found) > size
                # Python unpacks the other methods without any limit.
                or any(entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for entry in found)):
            raise ValueError


def convert(root, suffix, data):
    # Office auto-detects other formats. Accept only the requested document family.
    if suffix == "docx":
        check_office(data, "word/document.xml", 4096, 64 * MB)
    elif not data.startswith(OLE if suffix == "doc" else b"%PDF-"):
        raise ValueError
    source = root / f"source.{suffix}"
    source.write_bytes(data)
    run = runner(root, 35)
    pdf = source if suffix == "pdf" else to_pdf(run, root, source)
    if pdf.stat().st_size > 32 * MB:
        raise ValueError
    run("pdftotext", "-layout", "-enc", "UTF-8", pdf, "text")
    if (root / "text").stat().st_size > 2 * MB:
        raise ValueError
    run("pdftoppm", "-jpeg", "-jpegopt", "quality=82", "-scale-to", "1320", "-l", str(MAX_PAGES), pdf, "page")
    pages = pictures(root, "page")
    if not pages or sum(p.stat().st_size for p in pages) > 10 * MB:
        raise ValueError
    return bundle(root, (root / "text").read_bytes(), "text", pages)


def bundle(root, head, name, pages, first=1):
    path = root / "preview.zip"
    with zipfile.ZipFile(path, "w") as out:
        out.writestr(name, head)
        for i, page in enumerate(pages, first):
            out.write(page, f"{i}.jpg")
    return path.read_bytes()


# --- slides ---------------------------------------------------------------------------------------

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def widen_slide(data):
    """LibreOffice breaks a line at the width of its box although the box says wrap="none": the page titles of the
    group's template lose their upper half. Give such a box room for its longest line; its anchor side stays."""
    names = dict.fromkeys(name for _, name in ElementTree.iterparse(BytesIO(data), events=["start-ns"]))
    if len(names) > 100:  # each one costs more than the one before
        raise ValueError
    for prefix, uri in names:
        if prefix and not re.fullmatch(r"ns\d+", prefix):  # other parts name these prefixes in their values
            ElementTree.register_namespace(prefix, uri)
    tree, changed = ElementTree.fromstring(data), False
    for shape in tree.iter(P + "sp"):
        body, frame = shape.find(f"{P}txBody/{A}bodyPr"), f"{P}spPr/{A}xfrm/{A}"
        ext, off = shape.find(frame + "ext"), shape.find(frame + "off")
        if body is None or ext is None or off is None or body.get("wrap") != "none":
            continue
        need, align = 0, "l"
        for line in shape.iterfind(f"{P}txBody/{A}p"):
            width = 0
            for part in line.iter(A + "r"):
                style = part.find(A + "rPr")
                size = int((style.get("sz") if style is not None else None) or 1800) * 127
                width += sum(size if ord(c) > 0x2E7F else size * .62 for c in part.findtext(A + "t") or "")
            if width > need:
                style = line.find(A + "pPr")
                need, align = width, (style.get("algn") if style is not None else None) or "l"
        need, have = int(need * 1.06) + 190000, int(ext.get("cx"))
        if need > have:
            changed = True
            ext.set("cx", str(need))
            if align != "l":
                off.set("x", str(int(off.get("x")) - (need - have) // (2 if align == "ctr" else 1)))
    return ElementTree.tostring(tree, encoding="UTF-8", xml_declaration=True) if changed else data


def widen(data, target):
    until = time.monotonic() + 20  # runner() does not watch this process: a deck made to be slow stays as it is
    with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for entry in source.infolist():
            with source.open(entry) as f:
                part = f.read(entry.file_size + 1)  # not read(entry): it unpacks all there is, whatever size is stated
            if (re.fullmatch(r"ppt/slides/slide\d+\.xml", entry.filename) and b'wrap="none"' in part and len(part) < 4 * MB
                    and time.monotonic() < until):
                try:
                    part = widen_slide(part)
                except (ElementTree.ParseError, ValueError, TypeError):
                    pass  # shown as it is
            out.writestr(entry, part)


def colour(ppm):
    """Mean saturation of a small P6 picture: a result with a colour map over a page of black text."""
    pixels = ppm.split(b"\n", 3)[3]
    total = 0
    for i in range(0, len(pixels) - 2, 3):
        high = max(pixels[i:i + 3])
        total += (high - min(pixels[i:i + 3])) / high if high else 0
    return total


def convert_slides(root, suffix, data):
    source = root / f"source.{suffix}"
    if suffix == "pptx":
        check_office(data, "ppt/presentation.xml", 8192, 400 * MB)
        widen(data, source)
    elif data.startswith(OLE):
        source.write_bytes(data)
    else:
        raise ValueError
    run = runner(root, 150)
    pdf = to_pdf(run, root, source)
    source.unlink()
    run("pdftotext", "-enc", "UTF-8", pdf, "text")
    if (root / "text").stat().st_size > 2 * MB:
        raise ValueError
    texts = [[line.strip() for line in page.splitlines() if line.strip()]
             for page in (root / "text").read_text("utf-8", "replace").split("\f")[:-1]]
    run("pdftoppm", "-jpeg", "-jpegopt", "quality=82", "-scale-to", "1320", "-l", str(MAX_SLIDES), pdf, "page")
    pages = pictures(root, "page")
    if not pages or sum(p.stat().st_size for p in pages) > 40 * MB:
        raise ValueError

    # Every first slide looks alike. The picture for the lists is the most colourful result, without the name of the
    # section and its red line, which are the same on every deck too.
    results = [i for i, lines in enumerate(texts[:len(pages)], 1) if lines and re.match("研究成果|关键进展", lines[0])][:4]
    pick = min(3, len(pages))
    if results:
        shades = []
        for i in results:
            run("pdftoppm", "-scale-to", "160", "-f", str(i), "-l", str(i), "-singlefile", pdf, "small")
            shades.append(colour((root / "small.ppm").read_bytes()))
        pick = results[shades.index(max(shades))]
    crop = ["-x", "0", "-y", "42", "-W", "640", "-H", "318"] if results else []
    run("pdftoppm", "-jpeg", "-jpegopt", "quality=82", "-scale-to", "640", "-f", str(pick), "-l", str(pick), "-singlefile", *crop, pdf, "0")
    topics = [re.sub(r"\s+", " ", line[1:]).strip() for line in (texts[0] if texts else []) if line[0] in "\uf0d8➢➤►"]
    topics = [re.sub(r"(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff（])", "", topic)[:200] for topic in topics if topic][:12]
    info = json.dumps({"slides": len(texts), "topics": topics}, ensure_ascii=False).encode()
    return bundle(root, info, "info", [root / "0.jpg", *pages], first=0)


# --- packages -------------------------------------------------------------------------------------

TYPES = {b"7z\xbc\xaf\x27\x1c": "7z", b"Rar!\x1a\x07\x00": "rar", b"Rar!\x1a\x07\x01\x00": "rar5"}


def package_type(path):
    """From the first bytes: -t keeps 7-Zip away from its many other readers, whatever the file is called."""
    with path.open("rb") as f:
        head = f.read(8)
    for magic, kind in TYPES.items():
        if head.startswith(magic):
            return kind
    raise Refused("format")


@contextmanager
def seven_zip(*args, path, names=(), memory, seconds, errors=subprocess.DEVNULL):
    # The dummy password makes an encrypted package an error instead of a question.
    command = ["prlimit", f"--as={memory * MB}", f"--cpu={seconds}", "7zz", *args, "-bd", "-pnone",
               f"-t{package_type(path)}", "--", str(path), *names]
    with subprocess.Popen(command, cwd=path.parent, start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=errors) as proc:
        def stop():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        timer = Timer(seconds, stop)
        timer.start()
        try:
            yield proc
        finally:
            timer.cancel()
            if proc.poll() is None:
                stop()


def contents(path):
    """[[name, size, crc]] of the files in a 7z or rar."""
    # Reading stops at 4 MB: half a megabyte of 7z can hold a million empty files.
    with seven_zip("l", "-slt", "-sccUTF-8", path=path, memory=256, seconds=60, errors=subprocess.STDOUT) as proc:
        raw = proc.stdout.read(4 * MB + 1)
        if len(raw) > 4 * MB:
            raise Refused("crowded")
        code = proc.wait()
    text = raw.decode("utf-8", "replace")
    head, _, body = text.partition("\n----------\n")
    if "encrypted archive" in text or "Wrong password" in text or re.search(r"^Encrypted = \+", body, re.M):
        raise Refused("encrypted")
    if re.search(r"^(Multivolume|Volume Index) = (\+|[1-9])", head, re.M) or "Missing volume" in text:
        raise Refused("part")
    if code:
        raise Refused("broken")
    files = []
    for block in body.split("\n\n"):
        entry = dict(line.split(" = ", 1) for line in block.splitlines() if " = " in line)
        if entry.get("Path") and entry.get("Folder") != "+" and not entry.get("Attributes", "").startswith("D"):
            files.append([entry["Path"], int(entry.get("Size") or 0), entry.get("CRC", "")])
    return files


def extract(path, name):
    # A name that is there twice, or a folder, gives more than its own size: the backend compares.
    large = ["-mmemx=256m"] if package_type(path) == "rar5" else []  # its dictionaries go up to 256 MB
    with seven_zip("x", "-so", "-spd", "-mmt=1", *large, path=path, names=[name], memory=512, seconds=300) as proc:
        data = proc.stdout.read(DECK_LIMIT + 1)
        if len(data) > DECK_LIMIT:
            raise Refused("large")
        if proc.wait() or not data:
            raise Refused("broken")
    return data


# --- the service ----------------------------------------------------------------------------------

@contextmanager
def turn(lock, seconds):
    if not lock.acquire(timeout=seconds):
        raise Busy
    try:
        yield
    finally:
        lock.release()


class Render(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, status, body, kind="application/octet-stream"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code="-", size="-"):
        self.log_message("%s %s", urlsplit(self.path).path, str(code))  # not the names of members' files

    def save(self, path, length):
        with path.open("wb") as out:
            while length:
                chunk = self.rfile.read(min(length, MB))
                if not chunk:
                    raise ConnectionError
                out.write(chunk)
                length -= len(chunk)

    def work(self, job, query, length):
        if job in ("list", "extract"):
            # Received only when its turn has come: several of a gigabyte would fill the disk.
            with turn(*((LISTING, 60) if job == "list" else (WORK, 60))), tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
                path = Path(tmp) / "package"
                self.save(path, length)
                if job == "list":
                    return json.dumps(contents(path), ensure_ascii=False).encode()
                return extract(path, parse_qs(query).get("name", [""])[0])
        data = self.rfile.read(length)
        slides = job in ("pptx", "ppt")
        with turn(WORK, 60), tempfile.TemporaryDirectory(dir=SCRATCH if slides else None) as tmp:
            return (convert_slides if slides else convert)(Path(tmp), job, data)

    def do_POST(self):
        target, length = urlsplit(self.path), self.headers.get("Content-Length", "")
        limit = {"pdf": 8 * MB, "doc": 8 * MB, "docx": 8 * MB, "pptx": DECK_LIMIT, "ppt": DECK_LIMIT,
                 "list": PACKAGE_LIMIT, "extract": PACKAGE_LIMIT}.get(target.path[1:], 0)
        if not length.isdigit() or not 0 < int(length) <= limit:
            self.send_error(400)
            return
        try:
            out = self.work(target.path[1:], target.query, int(length))
        except Busy:
            self.close_connection = True
            self.reply(503, b"busy")
        except (ConnectionError, TimeoutError):  # the backend went away
            self.close_connection = True
        except Refused as exc:
            self.reply(422, str(exc).encode())
        except (OSError, ValueError, KeyError, NotImplementedError, RuntimeError, EOFError, zlib.error, zipfile.BadZipFile,
                subprocess.SubprocessError):
            self.reply(422, b"broken")
        else:
            self.reply(200, out)


class Server(ThreadingHTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    for left in SCRATCH.iterdir():  # of a job cut off by a restart
        shutil.rmtree(left, ignore_errors=True)
    Server(("", 8090), Render).serve_forever()
