"""The isolated ai-preview container (infra/ai-preview): documents and slides as pictures, what is in a 7z or rar."""

import zipfile
from contextlib import contextmanager
from http.client import HTTPException
from io import BytesIO

from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from rest_framework.exceptions import APIException, NotFound, Throttled

from .ai_gateway import Unavailable, exchange
from .files import open_stored

MB = 1024 * 1024


class PreviewUnavailable(APIException):
    status_code = 503
    default_code = "preview_unavailable"
    default_detail = "文档预览暂时不可用，请稍后再试"


class Refused(Exception):
    """The file is at fault, not the container; str() is its reason in one word."""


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


def call(job, data, *, limit, seconds=None, **params):
    """What the container answers to `data` (bytes, or a stored file of any size), at most `limit` bytes of it."""
    if not settings.PHASE_AI_PREVIEW_URL:
        raise PreviewUnavailable()
    try:
        with exchange(f"{settings.PHASE_AI_PREVIEW_URL}/{job}", data, "application/octet-stream",
                      seconds=seconds, params=params) as result:
            if result.status == 422:
                raise Refused(result.read(100).decode("ascii", "replace"))
            if result.status != 200:
                raise PreviewUnavailable()
            body = result.read(limit + 1)
    except (OSError, HTTPException, Unavailable):
        raise PreviewUnavailable() from None
    if len(body) > limit:
        raise PreviewUnavailable()
    return body


def unpack(bundle, head, first, most):
    """(content of the `head` file, number of pages) of the container's answer: pictures {first}.jpg and on."""
    try:
        with zipfile.ZipFile(BytesIO(bundle)) as z:
            pages = len(z.infolist()) - 2 + first
            if (not 1 <= pages <= most or z.namelist() != [head, *[f"{n}.jpg" for n in range(first, pages + 1)]]
                    or any(f.compress_type != zipfile.ZIP_STORED for f in z.infolist())):
                raise PreviewUnavailable()
            return z.read(head), pages
    except (ValueError, zipfile.BadZipFile):
        raise PreviewUnavailable() from None


def page_image(field_file, page):
    try:
        with open_stored(field_file) as stream, zipfile.ZipFile(stream) as z:
            image = z.read(f"{page}.jpg")
    except (OSError, KeyError, zipfile.BadZipFile):
        raise NotFound("预览文件缺失") from None
    response = HttpResponse(image, content_type="image/jpeg")
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
