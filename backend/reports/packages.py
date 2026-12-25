"""The package of a weekly report: what is in a zip, 7z or rar, which file is the PPT, and its slides as pictures.

A zip is read here with Python's own library. A 7z or rar goes to the isolated ai-preview container: the programs that
read those formats have a history of memory bugs, and this process holds every member's files."""

import json
import re
import zipfile
import zlib
from datetime import timedelta
from pathlib import PurePosixPath

from django.core.files.base import ContentFile
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import NotFound, Throttled, ValidationError

from core import renderer
from core.files import open_stored
from core.renderer import MB

from .models import ReportPackage
from .queries import day_label, saturday

KEEP = timedelta(days=15)
LIMIT = 1024 * MB
DECK_LIMIT = 50 * MB
CONTENTS_LIMIT = 4 * MB  # of the list of files alone: a small package can hold a million empty ones
MAX_SLIDES = 60
Preview = ReportPackage.Preview

UNREADABLE = "压缩包不完整，或是分卷中的一个，请重新压缩成一个文件"
REASONS = {"format": "只收 zip、7z 和 rar", "encrypted": "压缩包有密码，请去掉密码再交", "crowded": "压缩包里的文件太多"}


def refuse(reason):
    raise ValidationError({"file": [REASONS.get(reason, UNREADABLE)]})


def plain(name):
    return "".join(c for c in name.replace("\\", "/") if c.isprintable())


def zip_name(entry):
    if entry.flag_bits & 0x800:
        return entry.orig_filename
    raw = entry.orig_filename.encode("cp437", "replace")  # how zipfile read the bytes of a name without the UTF-8 mark
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return entry.orig_filename


def zip_files(stream):
    """[(name, size, checksum, entry)]"""
    try:
        end = zipfile._EndRecData(stream)  # how long the list of files is, before ZipFile loads it
        if end and end[zipfile._ECD_SIZE] > CONTENTS_LIMIT:
            refuse("crowded")
        with zipfile.ZipFile(stream) as z:
            found = [entry for entry in z.infolist() if not entry.is_dir()]
    except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError):
        refuse("broken")
    if any(entry.flag_bits & 1 for entry in found):
        refuse("encrypted")
    return [(plain(zip_name(entry)), entry.file_size, f"{entry.CRC:08X}", entry) for entry in found]


def contents(stream):
    """[(name, size, checksum, ...)] of the files in a package. Its first bytes decide what it is, not its name."""
    stream.seek(0)
    head = stream.read(8)
    stream.seek(0)
    if head.startswith(b"PK"):
        return zip_files(stream)
    if not head.startswith((b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07")):
        refuse("format")
    try:
        # A minute of waiting for another package, a minute of reading, and the way there.
        return json.loads(renderer.call("list", stream, limit=2 * CONTENTS_LIMIT, seconds=200))
    except renderer.Refused as exc:
        refuse(str(exc))


def describe(stream, name, owner, week_start):
    """The fields of a new ReportPackage: what a reader wants to know, and the PPT for the background command."""
    found = [f for f in contents(stream) if "__MACOSX/" not in f[0] and not PurePosixPath(f[0]).name.startswith(("~$", "._", ".DS_Store"))]
    if not found:
        raise ValidationError({"file": ["压缩包里没有文件"]})
    decks = [f for f in found if f[0].lower().endswith((".pptx", ".ppt")) and f[1]]
    filed = [f for f in decks if "01_周报" in plain(f[0]).split("/")[:-1]]
    ppt = max(filed or decks, key=lambda f: f[1], default=None)
    notes, preview = [], Preview.WAITING if ppt else Preview.NONE
    if not ppt:
        notes.append("没有找到 PPT")
    elif not filed:
        notes.append("没有 01_周报 文件夹")
    if ppt and (ppt[1] > DECK_LIMIT or len(ppt[0]) > 500):
        notes.append("PPT 超过 50 MB，不能预览")
        preview = Preview.FAILED
    if ppt and ppt[2]:
        same = ReportPackage.objects.filter(report__owner=owner, ppt_crc=ppt[2], ppt_size=ppt[1]).exclude(
            report__week_start=week_start).order_by("-report__week_start").select_related("report").first()
        if same:
            notes.append(f"PPT 和 {day_label(saturday(same.report.week_start))}的一样")
    if len(found) > 1000:
        notes.append("文件较多，清单只列前 1000 个")
    direction = re.search(r"(?<!\d)20\d{6}_([^_]+)\.\w+$", name)
    number = next((m[1] for f in found if (m := re.match(r"[^/]*_(\d{1,2})W_[^/]*/", f[0]))), "")
    return {
        "files": [{"name": plain(f[0])[:500], "size": f[1]} for f in found[:1000]],
        "direction": (direction[1] if direction else owner.research_direction)[:100], "number": number, "notes": notes,
        "ppt": ppt[0][:500] if ppt else "", "ppt_size": ppt[1] if ppt else 0, "ppt_crc": ppt[2] if ppt else "", "preview": preview,
    }


def take_deck(package):
    """The bytes of the PPT, from its copy or out of the package."""
    if package.deck:
        with open_stored(package.deck) as f:
            return f.read()
    with open_stored(package.file) as stream:
        if stream.read(2) != b"PK":
            stream.seek(0)
            # Unpacking a solid package of a gigabyte takes minutes; the container stops it after five.
            data = renderer.call("extract", stream, limit=DECK_LIMIT, seconds=400, name=package.ppt)
        else:
            entry = next(f[3] for f in zip_files(stream) if f[0] == package.ppt)
            if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise renderer.Refused("broken")  # Python unpacks the other methods without any limit
            with zipfile.ZipFile(stream) as z, z.open(entry) as f:
                # Not z.read(): it unpacks all there is, whatever size the package states. This checks the checksum too.
                data = f.read(package.ppt_size + 1)
    if len(data) != package.ppt_size:
        raise renderer.Refused("broken")
    return data


def keep(package, field, data, **values):
    """Store a file of the package, unless the student has replaced the package meanwhile."""
    stored = getattr(package, field)
    stored.save("ppt" + PurePosixPath(package.ppt).suffix if field == "deck" else "slides.zip", ContentFile(data), save=False)
    if ReportPackage.objects.filter(pk=package.pk).update(**{field: stored.name}, **values):
        return True
    stored.storage.delete(stored.name)
    return False


def convert_next():
    """Take the PPT out of one waiting package and turn it into pictures. The seconds to wait before the next call."""
    package = ReportPackage.objects.filter(preview=Preview.WAITING).order_by("attempts", "uploaded_at", "pk").first()
    if package is None:
        return 3
    row = ReportPackage.objects.filter(pk=package.pk)
    try:
        with renderer.preview_slot():
            data = take_deck(package)
            if not package.deck and not keep(package, "deck", data):
                return 0
            bundle = renderer.call(PurePosixPath(package.ppt).suffix.lower()[1:], data, limit=45 * MB, seconds=250)
        head, pages = renderer.unpack(bundle, "info", first=0, most=MAX_SLIDES)
        info = json.loads(head)
        notes = [*package.notes, f"PPT 有 {info['slides']} 页，只能预览前 {pages} 页"] if info["slides"] > pages else package.notes
        keep(package, "slides", bundle, slides_size=len(bundle), pages=pages, topics=[plain(topic) for topic in info["topics"]],
             notes=notes, preview=Preview.READY)
    except Throttled:  # a chat attachment is being converted
        return 3
    except renderer.PreviewUnavailable:
        row.update(attempts=F("attempts") + 1)
        row.filter(attempts__gte=3).update(preview=Preview.FAILED)
        return 60
    except (renderer.Refused, NotFound, StopIteration, ValidationError, ValueError, RuntimeError, EOFError, zlib.error,
            zipfile.BadZipFile):
        row.update(preview=Preview.FAILED)
    except Exception:  # a full disk, say. Behind the others: one package must not hold up everybody's preview.
        row.update(attempts=F("attempts") + 1)
        raise
    return 0


def clean_up():
    """Delete the packages once their last day (kept_until) is over, and the files a crash or a restored database left without a row."""
    for package in ReportPackage.objects.filter(uploaded_at__date__lt=timezone.localdate() - KEEP).exclude(file=""):
        files = [f for f in (package.file, package.deck) if f]
        ReportPackage.objects.filter(pk=package.pk).update(file="", deck="")
        ReportPackage.objects.filter(pk=package.pk, preview=Preview.WAITING).update(preview=Preview.FAILED)
        for f in files:
            f.storage.delete(f.name)
    storage = ReportPackage._meta.get_field("file").storage
    try:
        names = storage.listdir("reports")[1]
    except FileNotFoundError:
        return
    for name in names:
        if storage.get_modified_time(f"reports/{name}") < timezone.now() - KEEP - timedelta(days=2):
            storage.delete(f"reports/{name}")
