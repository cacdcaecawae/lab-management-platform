import re
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.db import DatabaseError, transaction
from django.db.models import F
from django.http import FileResponse
from django.utils import timezone
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from PIL import Image
from rest_framework.exceptions import NotFound, ValidationError

from core import renderer
from core.disk import check_write_space
from core.files import checked_upload, delete_on_commit, open_stored

from .gateway import clean_text
from .ledger import draft_since, writable
from .models import Attachment, Usage

MB = 1024 * 1024
TEXT_LIMIT = 48000
PAPERS = {".doc", ".docx", ".pdf"}
IMAGES = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
TEXT = {".md", ".txt", ".csv"}


def render(data, ext):
    try:
        bundle = renderer.call(ext[1:], data, limit=13 * MB)
    except renderer.Refused:
        raise ValidationError({"file": "无法打开文档，请检查格式、大小和密码保护"}) from None
    text, pages = renderer.unpack(bundle, "text", first=1, most=12)
    text = text.decode("utf-8", "replace").replace("\x00", "").strip()
    if not text:
        raise ValidationError({"file": "文档没有可提取的文字，请上传带文字的文档或将页面转为图片"})
    return bundle, pages, text


def check_drafts(access):
    if access.attachment_set.filter(turn=None, created_at__gte=draft_since()).count() >= 12:
        raise ValidationError({"file": "请确认已开通并清理未发送的附件"})


def check_image(data, ext):
    try:
        formats = [IMAGES[ext]]
        with Image.open(BytesIO(data), formats=formats) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                raise ValidationError({"file": "请上传不超过 1600 万像素的静态图片"})
            image.load()
        if ext == ".png":
            # PNG decoding alone can succeed with truncated chunks or missing checksums.
            with Image.open(BytesIO(data), formats=formats) as image:
                image.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ValidationError({"file": "图片损坏或格式与扩展名不符，请重新导出为 PNG 或 JPEG"}) from None


@contextmanager
def removed_on_failure(file):
    try:
        yield
    except Exception:
        # Queue after rollback. A lost commit reply could still leave a live row with this pk.
        if file.pk is None and file.original:
            try:
                file.queue_deletions()
            except DatabaseError:
                delete_on_commit([file.original, file.preview])
        raise


def keep_picture(turn, data):
    """A picture the model drew. It lives and goes with its conversation, as an attachment does."""
    ext = ".png" if data.startswith(b"\x89PNG") else ".jpg"
    check_image(data, ext)
    name = f"画图 {timezone.localtime():%Y-%m-%d %H%M%S}{ext}"
    file = Attachment(access_id=turn.conversation.access_id, turn=turn, name=name, size=len(data), drawn=True)
    with removed_on_failure(file), transaction.atomic():
        check_write_space(len(data))
        Usage.objects.filter(pk=turn.usage_id).update(pictures=F("pictures") + 1)
        file.original.save(name, ContentFile(data), save=False)
        file.save()
    return file


def upload(request, access):
    check_drafts(access)
    uploaded, name = checked_upload(request, max_size=8 * MB, types=PAPERS | TEXT | set(IMAGES))
    if len(name) > 255 or "\x00" in name:
        raise ValidationError({"file": "文件名无效"})
    ext = Path(name).suffix.lower()
    data = uploaded.read()
    file = Attachment(access=access, name=name, size=len(data))
    text, bundle = "", None
    if ext in PAPERS:
        with renderer.preview_slot():
            bundle, file.pages, text = render(data, ext)
    elif ext in TEXT:
        try:
            text = data.decode("utf-8-sig").strip()
        except UnicodeDecodeError:
            text = ""
        if not text or "\x00" in text:
            raise ValidationError({"file": "请上传有内容的 UTF-8 文本文件"})
    else:
        check_image(data, ext)
    file.text = text[:TEXT_LIMIT]
    file.truncated = len(text) > TEXT_LIMIT
    # Bound pending drafts even when the user closes the browser without sending.
    with removed_on_failure(file), transaction.atomic():
        grant = writable(request.user)
        if grant.pk != access.pk:
            raise NotFound()
        check_drafts(grant)
        if bundle:
            check_write_space(len(data) + len(bundle))
        file.original.save(name, ContentFile(data), save=False)
        if bundle:
            file.preview.save("preview.zip", ContentFile(bundle), save=False)
            file.preview_size = len(bundle)
        file.save()
    return file


def page_image(file, page):
    if not 1 <= page <= file.pages:
        raise NotFound()
    return renderer.page_image(file.preview, page)


def table_cells(line):
    cells = [""]
    for token in re.findall(r"\\[|\\]|[^\\|]+|.", line[1:-1]):
        if token == "|":
            if len(cells) == 16:
                return []
            cells.append("")
        else:
            cells[-1] += token[1:] if token.startswith("\\") and len(token) == 2 else token
    return [cell.strip() for cell in cells]


def word_file(turn):
    """Export editable content. Never run code or fetch links from an answer."""
    pictures = turn.pictures
    if not turn.answer and not pictures:
        raise NotFound()
    doc = Document()
    for key in ["Normal", "Title", "Heading 1", "Heading 2", "Heading 3"]:
        font = doc.styles[key].font
        font.name = "Calibri"
        doc.styles[key].element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(clean_text(turn.conversation.title), 0)
    table = None
    fence = ""
    lines = turn.answer.splitlines()
    for i, line in enumerate(lines):
        line = clean_text(line)
        if fence:
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
            else:
                code = doc.add_paragraph()
                code.paragraph_format.space_after = Pt(0)
                code.add_run(line).font.name = "Consolas"
            continue
        line = line.strip()
        if marker := re.match(r"^(`{3,}|~{3,})", line):
            fence = marker[1]
            table = None
            continue
        if not line:
            table = None
            continue
        if len(line) >= 2 and line.startswith("|") and line.endswith("|") and (cells := table_cells(line)):
            if table is None and (i + 1 == len(lines) or not re.fullmatch(r"\|[-: |]+\|", lines[i + 1].strip())):
                doc.add_paragraph(line)
                continue
            if table is None or len(table.columns) < len(cells):
                table = doc.add_table(rows=0, cols=len(cells), style="Light Shading Accent 1")
                after_header = True
            elif after_header:
                after_header = False
                if all(re.fullmatch(r":?-+:?", s) for s in cells):
                    continue
            for cell, value in zip(table.add_row().cells, cells):
                cell.text = value
            continue
        table = None
        if heading := re.match(r"^(#{1,6})\s+(.+)", line):
            doc.add_heading(heading[2], min(len(heading[1]), 3))
        elif line.startswith(("- ", "* ")):
            doc.add_paragraph(line[2:], "List Bullet")
        else:
            doc.add_paragraph(line)
    for picture in pictures:
        with open_stored(picture.original) as source:
            doc.add_picture(BytesIO(source.read()), width=Cm(14))
    if turn.sources:
        doc.add_heading("参考来源", 2)
        for ref in turn.sources:
            doc.add_paragraph(f"{ref['title']}  {ref['url']}", "List Bullet")
    out = BytesIO()
    doc.save(out)
    out.seek(0)
    return FileResponse(out, as_attachment=True, filename=f"Phase AI-{turn.pk}.docx")
