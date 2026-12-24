import re
import zipfile
from contextlib import contextmanager
from http.client import HTTPException
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import DatabaseError, connection, transaction
from django.http import FileResponse, HttpResponse
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from PIL import Image
from rest_framework.exceptions import APIException, NotFound, Throttled, ValidationError

from core.disk import check_write_space
from core.export import clean_text
from core.files import checked_upload, delete_on_commit, open_stored

from .gateway import Unavailable, post
from .ledger import draft_since, writable
from .models import Attachment

MB = 1024 * 1024
TEXT_LIMIT = 48000
PAPERS = {".doc", ".docx", ".pdf"}
IMAGES = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG"}
TEXT = {".md", ".txt", ".csv"}


class PreviewUnavailable(APIException):
    status_code = 503
    default_code = "preview_unavailable"
    default_detail = "文档预览暂时不可用，请稍后再试或上传纯文本"


@contextmanager
def preview_slot():
    # One renderer for all Gunicorn workers. Never queue their request threads for conversion.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(718503, 2)")
        if not cursor.fetchone()[0]:
            raise Throttled(detail="正在处理另一份文档，请稍后再上传")
        try:
            yield
        finally:
            cursor.execute("SELECT pg_advisory_unlock(718503, 2)")


def render(data, ext):
    if not settings.PHASE_AI_PREVIEW_URL:
        raise PreviewUnavailable()
    try:
        with post(settings.PHASE_AI_PREVIEW_URL + "/" + ext[1:], data, "application/octet-stream") as result:
            if result.status == 422:
                raise ValidationError({"file": "无法打开文档，请检查格式、大小和密码保护"})
            if result.status != 200:
                raise PreviewUnavailable()
            bundle = result.read(13 * MB + 1)
        if len(bundle) > 13 * MB:
            raise PreviewUnavailable()
        with zipfile.ZipFile(BytesIO(bundle)) as z:
            pages = len(z.infolist()) - 1
            if (not 1 <= pages <= 12 or z.namelist() != ["text", *[f"{n}.jpg" for n in range(1, pages + 1)]]
                    or any(f.compress_type != zipfile.ZIP_STORED or f.file_size > 10 * MB for f in z.infolist())):
                raise PreviewUnavailable()
            text = z.read("text").decode("utf-8").replace("\x00", "").strip()
            if not text:
                raise ValidationError({"file": "文档没有可提取的文字，请上传带文字的文档或将页面转为图片"})
            return bundle, pages, text
    except (OSError, HTTPException, ValueError, zipfile.BadZipFile, Unavailable):
        raise PreviewUnavailable() from None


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
        with preview_slot():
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
    try:
        with transaction.atomic():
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
    except Exception:
        # Queue after rollback. A lost commit reply could still leave a live row with this pk.
        if file.pk is None and file.original:
            try:
                file.queue_deletions()
            except DatabaseError:
                delete_on_commit([file.original, file.preview])
        raise
    return file


def page_image(file, page):
    if not 1 <= page <= file.pages:
        raise NotFound()
    try:
        with open_stored(file.preview) as stream, zipfile.ZipFile(stream) as z:
            image = z.read(f"{page}.jpg")
    except (OSError, KeyError, zipfile.BadZipFile):
        raise NotFound("预览文件缺失") from None
    response = HttpResponse(image, content_type="image/jpeg")
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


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
    if not turn.answer:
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
    if turn.sources:
        doc.add_heading("参考来源", 2)
        for ref in turn.sources:
            doc.add_paragraph(f"{ref['title']}  {ref['url']}", "List Bullet")
    out = BytesIO()
    doc.save(out)
    out.seek(0)
    return FileResponse(out, as_attachment=True, filename=f"Phase AI-{turn.pk}.docx")
