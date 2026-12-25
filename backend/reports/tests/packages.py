"""Packages as students make them."""
import json
import zipfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.models import User

ROOT = "20261219_15W_张三"
PPT = f"{ROOT}/01_周报/{ROOT}_周报.pptx"
FILES = {PPT: b"slides", f"{ROOT}/02_数据/第1组.csv": b"1,2", f"{ROOT}/04_代码/a.py": b"pass"}
JPEG = b"\xff\xd8\xff"


def owe_since(week_start):
    User.objects.filter(role="student", is_active=True).update(reports_since=week_start)


class Named(zipfile.ZipInfo):
    """An entry with a GBK name and no UTF-8 mark, as Windows writes it."""

    def _encodeFilenameFlags(self):
        return self.filename.encode("gb18030"), self.flag_bits & ~0x800


def zipped(files=None, name="张三_20261219_超声成像.zip", gbk=False):
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in (FILES if files is None else files).items():
            entry = (Named if gbk else zipfile.ZipInfo)(path)
            entry.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(entry, data)
    return SimpleUploadedFile(name, out.getvalue())


def pictures(pages=2, topics=("标定",), slides=None):
    """What the container answers to a PPT."""
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("info", json.dumps({"slides": slides or pages, "topics": list(topics)}))
        for n in range(pages + 1):
            z.writestr(f"{n}.jpg", JPEG + bytes([n]))
    return out.getvalue()
