import json
import socket
import time
import uuid
import zipfile
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from io import BytesIO
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connections, transaction
from django.utils import timezone
from docx import Document
from PIL import Image
from rest_framework.test import APIClient

from assistant import documents, gateway
from assistant.models import Access, Attachment, Conversation, PendingFileDeletion, Usage
from codex_access import magpie
from codex_access.models import CodexGrant
from codex_access.tests.site import setup_ai, update_ai
from core import renderer
from core.nas_storage import StorageUnavailable

BASE = "/api/ai/"
MODEL = "lab/test"
MEMBER_KEY = uuid.uuid4().hex
URL = "https://provider.invalid/v1"


@pytest.fixture(autouse=True)
def config(settings, group, other_group):
    setup_ai(group, url=URL, models=[MODEL], groups=[str(group.pk), str(other_group.pk)])
    settings.PHASE_AI_HISTORY_DAYS = 14


def enable(member, advisor):
    row = CodexGrant(group=member.group, member=member, changed_by=advisor, quota_amount=500, quota_period="month")
    row.sealed_key = magpie.key_cipher(row).encrypt(MEMBER_KEY.encode()).decode()
    row.save()
    return Access.objects.create(group=member.group, member=member, changed_by=advisor)


@pytest.fixture
def grant(group, student_a, advisor):
    return enable(student_a, advisor)


def prompt(**extra):
    return {"question": "对比试件", "request_id": str(uuid.uuid4()), "model": MODEL, **extra}


def consume(result):
    assert result.status_code == 200
    assert result["Cache-Control"] == "private, no-store"
    return [json.loads(line) for line in result.streaming_content]


def event(kind, **data):
    return f"event: {kind}\r\ndata: {json.dumps(dict(type=kind, **data))}\r\n\r\n".encode()


@pytest.fixture
def provider(monkeypatch, settings):
    calls = []

    @contextmanager
    def fake(url, data, content_type, key, managed, *, session):
        assert url == URL + "/responses"
        assert key == MEMBER_KEY
        assert session.startswith("phase-web-") and session[10:].isdigit()  # 我的用量 marks it as web
        calls.append(json.loads(data))
        final = {
            "usage": {"input_tokens": 103, "input_tokens_details": {"cached_tokens": 30}, "output_tokens": 18},
            "output": [{"type": "message", "content": [{"annotations": [
                {"type": "url_citation", "url": "https://example.org/paper", "title": "来源"},
                {"type": "url_citation", "url": "javascript:noop()"},
                {"type": "url_citation", "url": "https://[bad/"},
                {"type": "url_citation", "url": "https://example.org:bad/"},
            ]}]}],
        }
        stream = BytesIO(b": keepalive\n\n" + event("response.output_text.delta", delta="# 对比\n")
                         + event("response.output_text.delta", delta="|试件|强度|\n|---|---|\n|A\\|B|42|\n|C\\\\|28|\n| - | - |")
                         + event("response.completed", response=final))
        stream.status = 200
        yield stream

    monkeypatch.setattr(gateway, "post", fake)
    return calls


def test_approval_group_and_config(api, student_a, advisor, other_advisor, manager, ops, settings):
    client = api(student_a)
    assert client.get(BASE + "overview/").data["enabled"]
    assert not CodexGrant.objects.exists()
    assert api(ops).get(BASE + "overview/").status_code == 403
    assert api().get(BASE + "overview/").status_code == 403
    url = f"{BASE}members/{student_a.id}/"
    assert api(manager).patch(url, {"enabled": True}, format="json").status_code == 404
    assert client.get(BASE + "usage/").status_code == 403
    assert api(manager).get(BASE + "usage/").status_code == 200
    assert api(advisor).get(BASE + "usage/?month=xx").status_code == 400
    enable(student_a, advisor)
    assert client.get(BASE + "overview/").data["enabled"]
    CodexGrant.objects.update(quota_amount=0)
    assert not client.get(BASE + "overview/").data["enabled"]
    assert client.post(BASE + "send/", prompt(), format="json").status_code == 403
    update_ai(groups=[str(other_advisor.group_id)])
    assert client.get(BASE + "overview/").status_code == 404
    assert client.get("/api/auth/me/").data["ai_mode"] == "off"
    update_ai(groups=[])
    assert api(other_advisor).get(BASE + "usage/").status_code == 404


def test_thread_context_export_and_stats(api, grant, advisor, student_a, provider, settings):
    client = api(student_a)
    data = prompt(effort="high")
    update_ai(search=True)
    frames = consume(client.post(BASE + "send/", data, format="json"))
    item = frames[0]
    assert frames[-1]["state"] == "done"
    assert frames[-1]["sources"] == [{"url": "https://example.org/paper", "title": "来源"}]
    assert item["turn"]["question"] == data["question"]
    assert "".join(x.get("delta", "") for x in frames).startswith("# 对比")
    assert provider[0]["stream"] and not provider[0]["store"] and provider[0]["reasoning"]["effort"] == "high"
    assert provider[0]["tools"] == [{"type": "web_search"}]
    assert client.post(BASE + "send/", data, format="json").status_code == 409
    assert len(provider) == 1
    pk = item["conversation"]["id"]
    follow = dict(conversation_id=pk, last_turn_id=item["turn"]["id"])
    consume(client.post(BASE + "send/", prompt(**follow, question="单位呢？"), format="json"))
    stale = client.post(BASE + "send/", prompt(**follow), format="json")
    assert stale.status_code == 409 and stale.data["code"] == "stale_conversation" and len(provider) == 2
    assert [x["role"] for x in provider[1]["input"]] == ["user", "assistant", "user"]
    detail = client.get(f"{BASE}conversations/{pk}/").data
    assert len(detail["turns"]) == 2
    word = client.get(f"{BASE}turns/{item['turn']['id']}/word/")
    out = Document(BytesIO(b"".join(word.streaming_content)))
    assert len(out.tables) == 1 and len(out.tables[0].columns) == 2
    assert out.tables[0].cell(1, 0).text == "A|B"
    assert out.tables[0].cell(2, 0).text == "C\\"
    assert out.tables[0].cell(1, 1).text == "42"
    assert [cell.text for cell in out.tables[0].rows[3].cells] == ["-", "-"]
    assert any("来源" in p.text for p in out.paragraphs)
    assert client.delete(f"{BASE}conversations/{pk}/").status_code == 204
    assert not Conversation.objects.exists() and Usage.objects.count() == 2
    stats = client.get(BASE + "overview/").data["usage"]
    assert stats == dict(requests=2, completed=2)
    assert sum(u.input_tokens for u in Usage.objects.all()) == 206
    result = api(advisor).get(BASE + "usage/")
    assert next(m for m in result.data["members"] if m["id"] == student_a.id)["usage"] == stats
    assert sum(item["requests"] for item in result.data["daily"]) == 2
    assert "对比" not in result.content.decode()
    assert MEMBER_KEY not in result.content.decode()


def draws(monkeypatch, *results, text=""):
    calls = []

    @contextmanager
    def fake(url, data, content_type, key, managed, *, session):
        calls.append(json.loads(data))
        body = b"".join(
            event("response.image_generation_call.in_progress", item_id="ig")
            + event("response.output_item.done", item={"type": "image_generation_call", "status": "completed", "result": r})
            for r in results)
        if text:
            body += event("response.output_text.delta", delta=text)
        stream = BytesIO(body + event("response.completed", response={"usage": {}, "output": []}))
        stream.status = 200
        yield stream

    monkeypatch.setattr(gateway, "post", fake)
    return calls


@pytest.fixture
def photo():
    out = BytesIO()
    Image.effect_noise((1400, 1000), 90).convert("RGB").save(out, "JPEG", quality=95)
    assert len(out.getvalue()) > 2**20  # longer than one ordinary stream line may be
    return out.getvalue()


def test_a_drawing_stays_with_its_chat_and_can_be_changed_later(api, grant, student_a, student_b, advisor, monkeypatch, photo,
                                                                settings, django_capture_on_commit_callbacks):
    client = api(student_a)
    update_ai(search=True)
    calls = draws(monkeypatch, b64encode(photo).decode())
    frames = consume(client.post(BASE + "send/", prompt(model="codex/test"), format="json"))
    assert calls[0]["tools"] == [{"type": "web_search"}, gateway.DRAW]
    assert frames[1] == {"drawing": True} and frames[-1]["state"] == "done" and not frames[-1]["error"]
    picture = frames[2]["picture"]
    assert picture["name"].startswith("画图 ") and picture["name"].endswith(".jpg") and picture["size"] == len(photo)
    chat, turn = frames[0]["conversation"]["id"], frames[0]["turn"]["id"]
    saved = client.get(f"{BASE}conversations/{chat}/").data["turns"][0]
    assert saved["pictures"] == [picture] and saved["files"] == [] and saved["answer"] == ""
    file = f"{BASE}files/{picture['id']}/"
    assert b"".join(client.get(file).streaming_content) == photo
    enable(student_b, advisor)
    assert api(student_b).get(file).status_code == api(advisor).get(file).status_code == 404
    assert client.delete(file).status_code == 404  # only with its conversation
    word = Document(BytesIO(b"".join(client.get(f"{BASE}turns/{turn}/word/").streaming_content)))
    assert len(word.inline_shapes) == 1

    settings.PHASE_AI_PICTURES = 1
    consume(client.post(BASE + "send/", prompt(model="codex/test", question="改成蓝色", conversation_id=chat, last_turn_id=turn),
                        format="json"))
    asked = calls[1]["input"][-1]["content"]
    assert calls[1]["input"][-2] == {"role": "assistant", "content": "（只画了图）"}
    assert [part["type"] for part in asked] == ["input_text", "input_text", "input_image", "input_text"]
    assert asked[2]["image_url"] == "data:image/jpeg;base64," + b64encode(photo).decode()
    assert calls[1]["tools"] == [{"type": "web_search"}] and "画图次数已用完" in calls[1]["instructions"]
    assert "画图次数已用完" not in calls[0]["instructions"]

    with django_capture_on_commit_callbacks(execute=True):
        assert client.delete(f"{BASE}conversations/{chat}/").status_code == 204
    assert not Attachment.objects.exists() and not PendingFileDeletion.objects.exists()
    assert sum(Usage.objects.values_list("pictures", flat=True)) == 2  # deleting a chat gives no drawings back


def test_stop_prevents_the_next_drawing(api, grant, student_a, monkeypatch, photo):
    client = api(student_a)
    draws(monkeypatch, *[b64encode(photo).decode()] * 2)
    frames = client.post(BASE + "send/", prompt(model="codex/test"), format="json").streaming_content
    turn = json.loads(next(frames))["turn"]["id"]
    assert json.loads(next(frames)) == {"drawing": True}
    assert client.post(f"{BASE}turns/{turn}/stop/").data["stopped"]
    rest = [json.loads(frame) for frame in frames]
    assert [next(iter(frame)) for frame in rest] == ["picture", "state"] and rest[-1]["state"] == "interrupted"
    assert Attachment.objects.count() == Usage.objects.get().pictures == 1


def test_a_broken_drawing_is_reported_and_not_kept(api, grant, student_a, monkeypatch, photo):
    draws(monkeypatch, b64encode(photo[:5000]).decode(), text="画好了")
    frames = consume(api(student_a).post(BASE + "send/", prompt(model="codex/test"), format="json"))
    assert frames[-1]["state"] == "interrupted" and frames[-1]["error"] == "图片没能保存"
    assert not Attachment.objects.exists() and Usage.objects.get().pictures == 0


def test_late_connection_never_sends_the_request(monkeypatch):
    from core import ai_gateway as gateway
    clock = iter([0, gateway.RESPONSE_DEADLINE + 1])
    monkeypatch.setattr(gateway, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(gateway.HTTPConnection, "connect", lambda _: None)
    monkeypatch.setattr(gateway.HTTPConnection, "request", lambda *_: pytest.fail("sent after deadline"))
    with pytest.raises(gateway.Unavailable), gateway.exchange("http://example.invalid/", b"{}", "application/json"):
        pytest.fail("unexpected response")


def test_gateway_breaks_an_unfinished_line_even_while_bytes_keep_arriving(monkeypatch):
    from core import ai_gateway as gateway
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(3)
        monkeypatch.setattr(gateway, "RESPONSE_DEADLINE", 0.2)
        stop = Event()

        def trickle():
            writer, _ = server.accept()
            with writer:
                writer.settimeout(3)
                request = writer.recv(1024)
                assert request.startswith(b"POST ") and b"X-Magpie-Session: phase-web-7" in request
                writer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\ndata: {")
                for _ in range(60):
                    if stop.wait(.05):
                        return
                    try:
                        writer.sendall(b" ")
                    except OSError:
                        return

        start = time.monotonic()
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(trickle)
            try:
                with gateway.exchange(f"http://127.0.0.1:{server.getsockname()[1]}/responses", b"{}", "application/json",
                                      session="phase-web-7") as response:
                    with pytest.raises((gateway.Unavailable, ValueError, OSError)):
                        list(gateway.events(response))
            finally:
                stop.set()
                task.result(timeout=4)
        assert time.monotonic() - start < 2


def test_draft_order_survives_submission_and_history(api, grant, student_a, provider):
    client = api(student_a)
    ids = [client.post(BASE + "files/", {"file": SimpleUploadedFile(name, name.encode())}).data["id"]
           for name in ("control.txt", "sample.txt")]
    question = prompt(files=ids[::-1])
    first = consume(client.post(BASE + "send/", question, format="json"))[0]
    pk = first["conversation"]["id"]
    assert [part["text"].splitlines()[-1] for part in provider[0]["input"][0]["content"][:-1]] == [
        "sample.txt", "control.txt",
    ]
    saved = client.get(f"{BASE}conversations/{pk}/").data["turns"][0]
    for turn in (first["turn"], saved):
        assert [item["id"] for item in turn["files"]] == ids[::-1]


def text_upload(client):
    result = client.post(BASE + "files/", {"file": SimpleUploadedFile("记录.txt", b"the values")})
    assert result.status_code == 201
    return result.data["id"]


def test_large_multipart_rejected_before_session_csrf_reads_files(grant, student_a, monkeypatch):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(student_a)
    client.get("/api/auth/csrf/")
    monkeypatch.setattr("core.disk.DiskSpaceGuard.handle_raw_input", lambda *a, **kw: pytest.fail("parsed upload"))
    response = client.post(BASE + "files/", {"file": SimpleUploadedFile("test.txt", b"x" * (9 * documents.MB))},
                           HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
    assert response.status_code == 413


def picture(fmt, size=(24, 24)):
    data = BytesIO()
    Image.new("1", size).save(data, format=fmt)
    return data.getvalue()


@pytest.mark.parametrize("ext,fmt", [("png", "PNG"), ("jpg", "JPEG")])
def test_image_must_decode_before_it_becomes_a_draft(api, grant, student_a, ext, fmt):
    client = api(student_a)
    data = picture(fmt)
    for bad in (data[:-24], picture("PNG" if fmt == "JPEG" else "JPEG")):
        result = client.post(BASE + "files/", {"file": SimpleUploadedFile("图." + ext, bad)})
        assert result.status_code == 400
    assert not Attachment.objects.exists()
    result = client.post(BASE + "files/", {"file": SimpleUploadedFile("图." + ext, data)})
    assert result.status_code == 201
    assert Attachment.objects.get().original.read() == data


def test_small_compressed_image_has_a_pixel_limit(api, grant, student_a):
    image = SimpleUploadedFile("large.png", picture("PNG", (4001, 4000)))
    result = api(student_a).post(BASE + "files/", {"file": image})
    assert result.status_code == 400 and "1600" in str(result.data)
    assert not Attachment.objects.exists()


def test_missing_image_does_not_charge_for_follow_up(api, grant, student_a, provider):
    client = api(student_a)
    image = SimpleUploadedFile("缺失.png", picture("PNG"))
    file = client.post(BASE + "files/", {"file": image}).data
    first = consume(client.post(BASE + "send/", prompt(files=[file["id"]]), format="json"))[0]
    parts = provider[0]["input"][0]["content"]
    assert parts[0] == {"type": "input_text", "text": "图片《缺失.png》"}
    assert parts[1]["type"] == "input_image"
    Attachment.objects.get().original.delete(save=False)
    extra = text_upload(client)
    data = prompt(conversation_id=first["conversation"]["id"], last_turn_id=first["turn"]["id"], files=[extra])
    failed = client.post(BASE + "send/", data, format="json")
    assert failed.status_code == 404 and "缺失.png" in str(failed.data)
    assert failed.data["code"] == "missing_image"
    assert len(provider) == Usage.objects.count() == 1
    assert Attachment.objects.get(pk=extra).turn_id is None
    consume(client.post(BASE + "send/", prompt(files=[extra]), format="json"))


@pytest.mark.parametrize("status", ["interrupted", "failed"])
def test_retry_uses_original_files_only_in_their_own_chat(api, grant, student_a, provider, status):
    client = api(student_a)
    ids = [client.post(BASE + "files/", {"file": SimpleUploadedFile(n, n.encode())}).data["id"]
           for n in ["one.txt", "two.txt", "three.txt"]]
    first = consume(client.post(BASE + "send/", prompt(files=ids[:2]), format="json"))[0]
    chat = first["conversation"]["id"]
    follow = {"conversation_id": chat, "last_turn_id": first["turn"]["id"]}
    order = [ids[1], ids[2], ids[0]]
    assert client.post(BASE + "send/", prompt(**follow, files=order), format="json").status_code == 404
    Usage.objects.update(state=status)
    assert client.post(BASE + "send/", prompt(files=order), format="json").status_code == 404
    other = consume(client.post(BASE + "send/", prompt(), format="json"))[0]
    bad = prompt(conversation_id=other["conversation"]["id"], last_turn_id=other["turn"]["id"], files=order)
    assert client.post(BASE + "send/", bad, format="json").status_code == 404
    retry = consume(client.post(BASE + "send/", prompt(**follow, files=order), format="json"))[0]
    assert [part["text"].splitlines()[-1] for part in provider[-1]["input"][0]["content"][:-1]] == [
        "two.txt", "three.txt", "one.txt",
    ]
    saved = client.get(f"{BASE}conversations/{chat}/").data["turns"]
    assert [[f["id"] for f in turn["files"]] for turn in saved] == [ids[:2], order]
    assert retry["turn"]["files"] == saved[1]["files"]
    assert Attachment.objects.count() == 3
    follow["last_turn_id"] = retry["turn"]["id"]
    consume(client.post(BASE + "send/", prompt(**follow), format="json"))
    assert provider[-1]["input"][0] == provider[-2]["input"][0]
    assert client.delete(f"{BASE}conversations/{chat}/").status_code == 204
    assert not Attachment.objects.exists()


def test_chat_and_attachment_privacy(api, grant, student_a, student_b, manager, advisor, other_advisor, provider):
    owner = api(student_a)
    file = text_upload(owner)
    for user in [student_b, advisor, manager, other_advisor]:
        enable(user, advisor)
        stranger = api(user)
        link = f"{BASE}files/{file}/"
        for path in [link, link + "?text=1", link + "pages/1/"]:
            assert stranger.get(path).status_code == 404
        assert stranger.delete(link).status_code == 404
        assert stranger.post(BASE + "send/", prompt(files=[file]), format="json").status_code == 404
    assert not Usage.objects.exists()
    start = consume(owner.post(BASE + "send/", prompt(files=[file]), format="json"))[0]
    assert "the values" in provider[0]["input"][-1]["content"][0]["text"]
    pk = start["conversation"]["id"]
    assert owner.delete(f"{BASE}files/{file}/").status_code == 404
    for user in [student_b, advisor, manager, other_advisor]:
        stranger = api(user)
        assert stranger.get(BASE + "conversations/").data["count"] == 0
        assert stranger.get(f"{BASE}conversations/{pk}/").status_code == 404
        assert stranger.get(f"{BASE}turns/{start['turn']['id']}/word/").status_code == 404
        assert stranger.delete(f"{BASE}conversations/{pk}/").status_code == 404
        assert stranger.post(BASE + "send/", prompt(conversation_id=pk), format="json").status_code == 404
    student_a.group = other_advisor.group
    student_a.save()
    assert owner.get(f"{BASE}conversations/{pk}/").status_code == 404
    assert not owner.get(BASE + "overview/").data["usage"]
    others = api(other_advisor).get(BASE + "usage/").data
    assert not any(m["usage"] for m in others["members"])
    assert not others["daily"]
    assert any(m["id"] is None and m["usage"]["requests"] == 1 for m in api(advisor).get(BASE + "usage/").data["members"])


def test_history_search_covers_own_titles_and_questions(api, grant, student_a, student_b, advisor):
    def chat(access, title, *questions):
        row = Conversation.objects.create(access=access, title=title)
        for question in questions:
            usage = Usage.objects.create(access=access, request_id=uuid.uuid4(), model=MODEL, state="done")
            row.turns.create(usage=usage, question=question, effort="")
        return row

    titled = chat(grant, "超声衰减怎么算", "超声衰减怎么算")
    asked = chat(grant, "试件编号", "先看试件", "再比超声探头", "超声的耦合剂")
    chat(grant, "温度", "温度")
    chat(enable(student_b, advisor), "超声", "超声")
    stale = chat(grant, "超声旧对话", "超声")
    Conversation.objects.filter(pk=stale.pk).update(updated_at=timezone.now() - timedelta(days=15))
    client = api(student_a)
    found = client.get(BASE + "conversations/", {"search": "超声"}).data
    assert [row["id"] for row in found["results"]] == [asked.pk, titled.pk]  # once each, newest first
    assert found["count"] == 2
    paged = client.get(BASE + "conversations/", {"search": "超声", "page_size": 1, "page": 2}).data
    assert [row["id"] for row in paged["results"]] == [titled.pk] and paged["next"] is None
    assert client.get(BASE + "conversations/").data["count"] == 3
    assert client.get(BASE + "conversations/", {"search": "\x00"}).status_code == 400


@pytest.mark.django_db(transaction=True)
def test_limits_and_disconnected_stream(api, grant, student_a, provider):
    client = api(student_a)
    assert client.post(BASE + "send/", prompt(model="not-enabled"), format="json").status_code == 400
    result = client.post(BASE + "send/", prompt(), format="json")
    stream = iter(result.streaming_content)
    pk = json.loads(next(stream))["conversation"]["id"]
    next(stream)
    assert client.post(BASE + "send/", prompt(), format="json").status_code == 409
    assert client.delete(f"{BASE}conversations/{pk}/").status_code == 409
    result.close()
    row = Usage.objects.get()
    assert row.state == "interrupted" and row.turn.answer == "# 对比\n"
    CodexGrant.objects.update(quota_amount=0)
    assert client.post(BASE + "send/", prompt(), format="json").status_code == 403
    assert len(provider) == 1


@pytest.mark.parametrize("name", ["图片.png", "相片.jpg", "文章.pdf"])
def test_inline_preview_and_explicit_original_download(api, grant, student_a, name):
    file = Attachment.objects.create(access=grant, name=name, size=3, original=SimpleUploadedFile(name, b"abc"))
    client = api(student_a)
    url = f"{BASE}files/{file.pk}/"
    for query, mode in [("", "inline"), ("?download=1", "attachment")]:
        result = client.get(url + query)
        assert result["Content-Disposition"].startswith(mode + ";")
        assert b"".join(result.streaming_content) == b"abc"


def test_preview_and_original_must_fit_before_either_is_saved(api, grant, student_a, monkeypatch, settings):
    settings.MIN_FREE_DISK = 1024
    # Not free_bytes itself: a module first imported during this test would keep the stand-in for good.
    monkeypatch.setattr("core.disk.shutil.disk_usage", lambda _: SimpleNamespace(free=settings.MIN_FREE_DISK + 4096))
    monkeypatch.setattr(documents, "render", lambda *_: (b"x" * 4096, 1, "文档"))
    monkeypatch.setattr(documents, "ContentFile", lambda *_: pytest.fail("started writing"))
    result = api(student_a).post(BASE + "files/", {"file": SimpleUploadedFile("paper.pdf", b"original")})
    assert result.status_code == 507
    assert not Attachment.objects.exists()


def test_drafts_document_preview_and_prune(api, grant, student_a, monkeypatch, settings, provider, django_capture_on_commit_callbacks):
    client = api(student_a)
    settings.PHASE_AI_PREVIEW_URL = "http://converter.invalid"
    assert client.post(BASE + "files/", {"file": SimpleUploadedFile("bad.png", b"not an image")}).status_code == 400
    assert client.post(BASE + "files/", {"file": SimpleUploadedFile("doc.html", b"<h1>")}).status_code == 400
    assert client.post(BASE + "files/", {"file": SimpleUploadedFile("doc.txt", b"x" * (8 * 1024**2 + 1))}).status_code == 413

    @contextmanager
    def convert(url, data, mime, **_):
        assert url.endswith("/docx")
        stream = BytesIO()
        with zipfile.ZipFile(stream, "w") as z:
            z.writestr("text", "首页\f第二页")
            z.writestr("1.jpg", b"first")
            z.writestr("2.jpg", b"second")
        stream.seek(0)
        stream.status = 200
        yield stream

    monkeypatch.setattr(renderer, "exchange", convert)
    file = client.post(BASE + "files/", {"file": SimpleUploadedFile("test.docx", b"example")}).data
    url = f"{BASE}files/{file['id']}/"
    assert not provider and file["pages"] == 2
    stored = Attachment.objects.get(pk=file["id"])
    assert stored.preview_size == stored.preview.size > 0
    assert client.get(url + "pages/1/").content == b"first"
    assert client.get(url + "pages/2/").content == b"second"
    assert client.get(url + "pages/3/").status_code == 404
    assert b"".join(client.get(url).streaming_content) == b"example"
    consume(client.post(BASE + "send/", prompt(files=[file["id"]]), format="json"))
    assert "第二页" in provider[0]["input"][-1]["content"][0]["text"]
    text_upload(client)
    blobs = [f for obj in Attachment.objects.all() for f in [obj.original, obj.preview] if f]
    past = timezone.now() - timedelta(days=15)
    Attachment.objects.update(created_at=past)
    Conversation.objects.update(updated_at=past)
    assert client.get(url).status_code == 404
    assert not client.get(BASE + "overview/").data["drafts"]
    assert client.get(BASE + "conversations/").data["count"] == 0
    update_ai(groups=[])
    with django_capture_on_commit_callbacks(execute=True):
        call_command("prune_ai")
    assert all(not f.storage.exists(f.name) for f in blobs)
    assert not Attachment.objects.exists()
    assert Usage.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_failed_attachment_insert_still_deletes_when_queue_unavailable(grant, monkeypatch):
    stored = []

    def fail_insert(file):
        stored.append(file.original)
        raise DatabaseError("insert failed")

    def fail_queue(file):
        raise DatabaseError("queue offline")

    monkeypatch.setattr(Attachment, "save", fail_insert)
    monkeypatch.setattr(Attachment, "queue_deletions", fail_queue)
    request = SimpleNamespace(user=grant.member, FILES={"file": SimpleUploadedFile("data.txt", b"original")})
    with pytest.raises(DatabaseError, match="insert failed"):
        documents.upload(request, grant)
    assert len(stored) == 1 and not stored[0].storage.exists(stored[0].name)


@pytest.mark.django_db(transaction=True)
def test_failed_preview_write_retries_original_cleanup(api, grant, student_a, monkeypatch):
    storage = Attachment._meta.get_field("original").storage
    save = storage._save

    def save_original_only(name, data):
        if name.endswith(".zip"):
            raise StorageUnavailable()
        return save(name, data)

    def offline(*_):
        raise StorageUnavailable()

    with monkeypatch.context() as patch:
        patch.setattr(documents, "render", lambda *_: (b"preview", 1, "text"))
        patch.setattr(storage, "_save", save_original_only)
        patch.setattr(storage, "delete", offline)
        result = api(student_a).post(BASE + "files/", {"file": SimpleUploadedFile("paper.pdf", b"original")})
        assert result.status_code == 503 and not Attachment.objects.exists()
    path = PendingFileDeletion.objects.get().path
    assert path.endswith(".pdf") and storage.exists(path)
    call_command("prune_ai")
    assert not PendingFileDeletion.objects.exists() and not storage.exists(path)


@pytest.mark.django_db(transaction=True)
def test_attachment_cleanup_survives_rollback_and_offline_storage(api, grant, student_a, monkeypatch):
    item = Attachment.objects.create(
        access=grant, name="paper.pdf", size=3, original=SimpleUploadedFile("paper.pdf", b"abc"),
        preview=SimpleUploadedFile("preview.zip", b"def"),
    )
    paths = {item.original.name, item.preview.name}
    storage = item.original.storage
    with transaction.atomic():
        Attachment.objects.all().delete()
        assert set(PendingFileDeletion.objects.values_list("path", flat=True)) == paths
        transaction.set_rollback(True)
    assert not PendingFileDeletion.objects.exists() and all(storage.exists(p) for p in paths)

    def offline(*_):
        raise StorageUnavailable()

    with monkeypatch.context() as patch:
        patch.setattr(storage, "delete", offline)
        assert api(student_a).delete(f"{BASE}files/{item.pk}/").status_code == 204
        assert not Attachment.objects.exists()
        with pytest.raises(CommandError, match="2 个文件"):
            call_command("prune_ai")
        assert set(PendingFileDeletion.objects.values_list("path", flat=True)) == paths
    storage.delete(item.original.name)  # A prior worker may have stopped before removing the pending row.
    call_command("prune_ai")
    assert not PendingFileDeletion.objects.exists() and not any(storage.exists(p) for p in paths)


def test_failure_no_leak_or_retry(api, grant, student_a, monkeypatch):
    @contextmanager
    def fake(*args, **kwargs):
        stream = BytesIO(event("response.output_text.delta", delta="已收到") + b"data: bad secret\n\n")
        stream.status = 200
        yield stream

    monkeypatch.setattr(gateway, "post", fake)
    frames = consume(api(student_a).post(BASE + "send/", prompt(), format="json"))
    assert frames[-1]["state"] == "interrupted" and "secret" not in str(frames)
    assert Usage.objects.get().turn.answer == "已收到"


@pytest.mark.django_db(transaction=True)
def test_concurrent_windows_share_one_slot(api, grant, student_a, provider):
    barrier = Barrier(2, timeout=10)

    def submit():
        try:
            client = api(student_a)
            barrier.wait()
            return client.post(BASE + "send/", prompt(), format="json")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [job.result() for job in [pool.submit(submit) for _ in range(2)]]
    assert sorted(r.status_code for r in responses) == [200, 409]
    consume(next(r for r in responses if r.status_code == 200))
    assert Usage.objects.get().state == "done" and len(provider) == 1


@pytest.mark.django_db(transaction=True)
def test_slow_image_read_does_not_reserve_the_last_slot(api, grant, student_a, student_b, advisor, provider,
                                                       settings, monkeypatch):
    settings.PHASE_AI_PARALLEL = 1
    enable(student_b, advisor)
    image = Attachment.objects.create(access=grant, name="test.png", size=3, original=SimpleUploadedFile("test.png", b"abc"))
    reading, resume = Event(), Event()
    original = gateway.open_stored

    def delayed(file):
        reading.set()
        assert resume.wait(timeout=10)
        return original(file)

    monkeypatch.setattr(gateway, "open_stored", delayed)

    def submit(user, files):
        try:
            return api(user).post(BASE + "send/", prompt(files=files), format="json")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        waiting = pool.submit(submit, student_a, [image.pk])
        try:
            assert reading.wait(timeout=5)
            other = pool.submit(submit, student_b, []).result(timeout=5)
        finally:
            resume.set()
        assert waiting.result().status_code == 429
    consume(other)
    image.refresh_from_db()
    assert image.turn_id is None and not Usage.objects.filter(access=grant).exists()


@pytest.mark.django_db(transaction=True)
def test_recovery_and_budget(api, student_a, student_b, grant, advisor, provider, settings):
    settings.PHASE_AI_PARALLEL = 1
    enable(student_b, advisor)
    client = api(student_a)
    other = api(student_b)
    first = client.post(BASE + "send/", prompt(), format="json")
    assert other.post(BASE + "send/", prompt(), format="json").status_code == 429
    first.close()
    Usage.objects.update(created_at=timezone.now() - timedelta(minutes=6))
    consume(other.post(BASE + "send/", prompt(), format="json"))
    assert Usage.objects.get(access=grant).state == "interrupted"
    assert Usage.objects.get(access=grant).input_tokens is None
    assert len(provider) == 1
    update_ai(admin_key="")
    assert client.post(BASE + "send/", prompt(), format="json").status_code == 503
    assert Usage.objects.count() == 2


def test_unmetered_and_non_xml_text(api, grant, student_a, monkeypatch):
    @contextmanager
    def fake(*args, **kwargs):
        stream = BytesIO(event("response.output_text.delta", delta="\x00数\udc10值\uffff")
                         + event("response.completed", response={}))
        stream.status = 200
        yield stream

    monkeypatch.setattr(gateway, "post", fake)
    client = api(student_a)
    frames = consume(client.post(BASE + "send/", prompt(question="问题\x01"), format="json"))
    assert frames[1]["delta"] == "数值"
    assert Usage.objects.get(access=grant).input_tokens is None
    word = client.get(f"{BASE}turns/{frames[0]['turn']['id']}/word/")
    assert Document(BytesIO(b"".join(word.streaming_content))).paragraphs[1].text == "数值"


def test_preview_error_and_draft_ownership(api, grant, student_a, settings, monkeypatch):
    client = api(student_a)
    settings.PHASE_AI_PREVIEW_URL = ""

    def upload():
        return client.post(BASE + "files/", {"file": SimpleUploadedFile("file.docx", b"bad")})

    assert upload().status_code == 503

    @contextmanager
    def bad(*_, **__):
        stream = BytesIO()
        stream.status = 422
        yield stream

    settings.PHASE_AI_PREVIEW_URL = "http://converter.invalid"
    monkeypatch.setattr(renderer, "exchange", bad)
    assert upload().status_code == 400
    assert not Attachment.objects.exists()
    draft = text_upload(client)
    assert client.post(BASE + "send/", prompt(files=[draft, draft]), format="json").status_code == 404
    assert client.get(BASE + "overview/").data["drafts"][0]["id"] == draft
    assert client.delete(f"{BASE}files/{draft}/").status_code == 204
    assert not Usage.objects.exists()


def test_only_owner_can_stop_even_when_next_event_is_completion(api, grant, student_a, student_b, advisor,
                                                                other_advisor, provider):
    client = api(student_a)
    result = client.post(BASE + "send/", prompt(), format="json")
    stream = iter(result.streaming_content)
    first = json.loads(next(stream))
    path = f"{BASE}turns/{first['turn']['id']}/stop/"
    for other in [student_b, advisor, other_advisor]:
        assert api(other).post(path).status_code == 404
    assert json.loads(next(stream))["delta"]
    assert json.loads(next(stream))["delta"]
    assert client.post(path).data["stopped"]
    assert client.post(path).data["stopped"]
    assert client.post(BASE + "send/", prompt(), format="json").status_code == 409
    assert client.delete(f"{BASE}conversations/{first['conversation']['id']}/").status_code == 409
    assert json.loads(next(stream))["state"] == "interrupted"
    row = Usage.objects.get()
    assert row.state == "interrupted" and row.input_tokens == 103
    assert row.turn.answer.startswith("# 对比") and row.turn.sources == []
    assert not client.post(path).data["stopped"]


def test_stop_before_upstream_call_and_late_stop(api, grant, student_a, provider):
    client = api(student_a)
    stream = iter(client.post(BASE + "send/", prompt(), format="json").streaming_content)
    turn = json.loads(next(stream))["turn"]["id"]
    assert client.post(f"{BASE}turns/{turn}/stop/").data["stopped"]
    assert json.loads(next(stream))["state"] == "interrupted" and not provider
    first = consume(client.post(BASE + "send/", prompt(), format="json"))[0]
    assert not client.post(f"{BASE}turns/{first['turn']['id']}/stop/").data["stopped"]
    assert Usage.objects.filter(state="done").count() == 1


def test_word_preserves_indentation_inside_fenced_blocks(api, grant, student_a, provider):
    client = api(student_a)
    consume(client.post(BASE + "send/", prompt(), format="json"))
    turn = Usage.objects.get().turn
    turn.answer = "## 说明\n```py\n# 注释\nif True:\n    pass\n\n|原文|\n```\n- 结束"
    result = documents.word_file(turn)
    doc = Document(BytesIO(b"".join(result.streaming_content)))
    assert [p.text for p in doc.paragraphs[1:-2]] == ["说明", "# 注释", "if True:", "    pass", "", "|原文|", "结束"]
    assert doc.paragraphs[-2].text == "参考来源" and doc.paragraphs[-1].text.endswith("example.org/paper")
    assert not doc.tables and doc.paragraphs[2].style.name == "Normal"

    turn.answer = "|x| + |y|\n|向量|\n|试件|均值|标准差|\n|---|---|---|\n|甲|42|\n|乙|38|2|"
    doc = Document(BytesIO(b"".join(documents.word_file(turn).streaming_content)))
    assert [p.text for p in doc.paragraphs[1:3]] == ["|x| + |y|", "|向量|"]
    assert len(doc.tables) == 1
    assert [[c.text for c in row.cells] for row in doc.tables[0].rows] == [
        ["试件", "均值", "标准差"], ["甲", "42", ""], ["乙", "38", "2"],
    ]


@pytest.mark.django_db(transaction=True)
def test_preview_slot_returns_busy_without_calling_converter(api, grant, student_a, monkeypatch):
    monkeypatch.setattr(documents, "render", lambda *_: pytest.fail("unexpected conversion"))

    def upload():
        try:
            return api(student_a).post(BASE + "files/", {"file": SimpleUploadedFile("file.docx", b"test")}).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with renderer.preview_slot():
            assert pool.submit(upload).result(timeout=10) == 429
        for _ in range(12):
            text_upload(api(student_a))
        assert pool.submit(upload).result(timeout=10) == 400
    assert not Attachment.objects.filter(name="file.docx").exists()

def test_member_catalog_uses_scoped_key_without_exposing_provider_data(api, grant, student_a, monkeypatch):
    from core import ai_gateway

    rows = [{"id": "demo/gpt-6.3-astra", "display_name": "GPT-6.3 Astra", "reasoning_levels": [
        "low", "high", "max", "ultra", "persistent"], "private": "hidden"},
        {"id": "new/other", "supported_reasoning_levels": [{"effort": "medium"}]},
        {"id": "bad\n/name"}, None, {"id": ["invalid"]}]

    @contextmanager
    def directory(url, data, content_type, key, managed, seconds):
        assert (url, key, data) == (URL + "/models", MEMBER_KEY, None)
        response = BytesIO(json.dumps({"data": rows}).encode())
        response.status = 200
        yield response

    monkeypatch.setattr(ai_gateway, "exchange", directory)
    client = api(student_a)
    result = client.post(BASE + "catalog/")
    assert result.data == [{"id": "demo/gpt-6.3-astra", "name": "GPT-6.3 Astra", "efforts": ["low", "high", "max"]},
                           {"id": "new/other", "name": "other", "efforts": ["medium"]}]
    rows.clear()
    assert client.post(BASE + "catalog/").data == []
    assert not Usage.objects.exists()
    CodexGrant.objects.update(quota_amount=0)
    assert client.post(BASE + "catalog/").status_code == 403
