import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest
from django.core import signing
from django.core.cache import cache
from django.utils import timezone

from accounts import two_factor
from accounts.models import this_monday
from agent_access import keys, mcp, registry
from agent_access.models import AgentKey
from core import modules
from core.models import ModuleSettings
from reports.models import ReportPackage, WeeklyReport
from reports.tests.packages import PPT, zipped

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-Passphrase-1224"


def switch(*off):
    ModuleSettings.objects.update_or_create(pk=1, defaults={"enabled": sorted((modules.BUSINESS | {"agent"}) - set(off))})


@pytest.fixture(autouse=True)
def opened(db):
    switch()
    cache.clear()


def connect(client, user, computer="PC", tool="claude"):
    response = client.post("/api/agent/connect/", {"code": keys.new_code(user), "client": tool, "computer": computer}, secure=True)
    assert response.status_code == 200, response.content
    return response.content.decode().split("\n")[0]


def send(client, token, body, **headers):
    raw = body if isinstance(body, (str, bytes)) else json.dumps(body)
    return client.post("/api/mcp/", raw, content_type="application/json", secure=True,
                       headers={"Authorization": f"Bearer {token}", **headers})


def rpc(client, token, method, params=None):
    return send(client, token, {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).json()


def use(client, token, name, **arguments):
    """(what the model reads, whether it is an error)"""
    result = rpc(client, token, "tools/call", {"name": name, "arguments": arguments})["result"]
    text = result["content"][0]["text"]
    return (text, True) if result["isError"] else (json.loads(text), False)


def names(client, token):
    return {t["name"] for t in rpc(client, token, "tools/list")["result"]["tools"]}


@pytest.fixture
def week(api, student_a, student_b):
    sent = {}
    for student in (student_a, student_b):
        package = zipped({PPT: student.username.encode() * 50})
        package.name = f"{student.username}_20261219_机密方向$(x)`y`.zip"
        sent[student.pk] = package.read()
        package.seek(0)
        response = api(student).post("/api/reports/package/", {"week_start": str(this_monday()), "file": package})
        assert response.status_code == 201, response.content
    return sent


# ---- the endpoint

def test_handshake_and_the_rules_around_it(client, student_a):
    token = connect(client, student_a)
    for asked, given in {"2025-11-25": "2025-11-25", "2025-06-18": "2025-06-18", "2099-01-01": "2025-11-25"}.items():
        result = rpc(client, token, "initialize", {"protocolVersion": asked})["result"]
        assert result["protocolVersion"] == given and result["capabilities"] == {"tools": {}}
    assert rpc(client, token, "ping")["result"] == {}
    assert rpc(client, token, "resources/list")["error"]["code"] == -32601
    for name in ("nothing", None, ["my_profile"]):
        assert rpc(client, token, "tools/call", {"name": name})["error"]["code"] == -32602
    note = send(client, token, {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (note.status_code, note.content) == (202, b"")
    for body in ("{", "[]", b"\xff"):
        assert send(client, token, body).status_code == 400
    probe = {"jsonrpc": "2.0", "id": 1, "method": "server/discover"}
    assert send(client, token, probe, **{"MCP-Protocol-Version": "2026-07-28"}).status_code == 400
    assert send(client, token, probe, Origin="https://elsewhere.example").status_code == 403
    assert client.get("/api/mcp/", secure=True, headers={"Accept": "text/event-stream"}).status_code == 405
    assert client.delete("/api/mcp/", secure=True).status_code == 405
    refused = send(client, "x" * 43, probe)
    assert refused.status_code == 401 and "重新复制" in refused.json()["error"]["message"]
    assert client.post("/api/mcp/", "{}", content_type="application/json").status_code == 403  # plain HTTP


def test_every_tool_says_whether_it_writes(client, student_a, advisor):
    for user in (student_a, advisor):
        listed = rpc(client, connect(client, user), "tools/list")["result"]["tools"]
        assert {item["annotations"]["readOnlyHint"] for item in listed} == {True, False}
        for item in listed:
            hints = item["annotations"]
            assert hints["readOnlyHint"] is not hints["destructiveHint"]
            assert item["inputSchema"]["additionalProperties"] is False
            assert registry.TOOLS[item["name"]].write == hints["destructiveHint"]


def test_arguments_limits_and_unexpected_errors(client, advisor, monkeypatch):
    token = connect(client, advisor)
    text, error = use(client, token, "group_weekly_reports", week="2026-12-14")
    assert error and "week_start" in text  # the endpoint would have answered for another week
    assert use(client, token, "group_weekly_reports", week_start="上周")[1]
    assert "周一" in use(client, token, "group_weekly_reports", week_start="2026-12-15")[0]
    monkeypatch.setattr(registry.TOOLS["group_weekly_reports"], "run", lambda *a, **k: 1 / 0)
    text, error = use(client, token, "group_weekly_reports", week_start="2026-12-14")
    assert error and "不要直接重试" in text
    monkeypatch.setattr(mcp.CallRate, "rate", "1/min")
    cache.clear()
    use(client, token, "group_weekly_reports", week_start="2026-12-14")
    assert "太频繁" in use(client, token, "group_weekly_reports", week_start="2026-12-14")[0]


def test_ten_writes_a_minute(client, advisor):
    token = connect(client, advisor)
    answers = [use(client, token, "remind_missing_weekly_reports", week_start=str(this_monday()))[0] for _ in range(11)]
    assert ["太频繁" in str(answer) for answer in answers] == [False] * 10 + [True]


def test_a_new_field_is_not_passed_on():
    row = {"id": 1, "owner": {"name": "甲", "username": "2026001"}, "package": None, "tags": ["x"], "rows": [{"a": 1}]}
    assert registry.pick(row, "id", "tags", member="owner.name", size="package.size") == {"id": 1, "tags": ["x"], "member": "甲", "size": None}
    for field in ("owner", "rows"):
        with pytest.raises(TypeError):
            registry.pick(row, field)


# ---- codes and keys

def test_code_asks_for_the_password_and_works_once(api, client, student_a):
    student_a.set_password(PASSWORD)
    student_a.save()
    browser = api(student_a)
    assert browser.post("/api/agent/code/", {"password": "wrong"}, format="json", secure=True).status_code == 400
    code = browser.post("/api/agent/code/", {"password": PASSWORD}, format="json", secure=True).data["code"]
    form = {"code": code, "client": "codex", "computer": "实验室电脑"}
    first = client.post("/api/agent/connect/", form, secure=True)
    token, name = first.content.decode().split("\n")[:2]
    assert (first.status_code, name) == (200, student_a.display_name)
    assert client.post("/api/agent/connect/", form, secure=True).status_code == 400
    assert not AgentKey.objects.filter(digest=token).exists()  # only its digest is kept
    assert browser.get("/api/agent/connections/", secure=True).data == []  # nothing has got through with it yet
    row = AgentKey.objects.get()
    assert row.expires_at < timezone.now() + timedelta(minutes=11)
    rpc(client, token, "ping")
    listed = browser.get("/api/agent/connections/", secure=True).data
    assert [(r["client"], r["computer"]) for r in listed] == [("Codex", "实验室电脑")]
    assert listed[0]["expires_at"] > timezone.now() + timedelta(days=89)


def test_who_gets_no_code(api, student_a):
    assert "agent" not in modules.defaults()  # ops turns it on
    code = keys.new_code(student_a)
    student_a.is_superuser = True
    student_a.save()
    assert api(student_a).get("/api/agent/connections/", secure=True).status_code == 404
    assert keys.redeem(code, "codex", "PC") is None


def test_code_asks_for_the_second_factor(api, student_a):
    secret = b"x" * 20
    student_a.set_password(PASSWORD)
    student_a.totp_secret = two_factor.cipher().encrypt(secret).decode()
    student_a.totp_enabled_at = timezone.now()
    student_a.recovery_hashes = [two_factor.recovery_hash(student_a, "RECOVERY")]
    student_a.save()

    def ask(**code):
        return api(student_a).post("/api/agent/code/", {"password": PASSWORD, **code}, format="json", secure=True).status_code

    assert [ask(), ask(code="000000"), ask(code="RECOVERY")] == [400, 400, 400]
    assert ask(code=two_factor.totp(secret, int(time.time()) // 30)) == 200


def test_no_code_looks_like_a_powershell_parameter(student_a, monkeypatch):
    drawn = iter(["-" + "a" * 42, "b" * 43])
    monkeypatch.setattr(keys.secrets, "token_urlsafe", lambda size: next(drawn))
    assert keys.new_code(student_a) == "b" * 43


@pytest.mark.skipif(not (shutil.which("sh") and shutil.which("curl")), reason="needs sh and curl")
def test_setup_script_changes_only_its_own_part_of_the_codex_file(live_server, settings, student_a, tmp_path):
    settings.DEBUG = True  # plain HTTP
    config = tmp_path / "config.toml"
    config.write_text('model = "我的"\n\n[mcp_servers.phase]\nurl = "https://old/"\n\n[mcp_servers.phase.http_headers]\n'
                      'Authorization = "Bearer OLD"\n\n[mcp_servers.other]\nargs = ["[a]"]', "utf-8")
    script = Path(keys.__file__).with_name("setup") / "connect.sh"

    def run(code):
        done = subprocess.run(["sh", "-s", "--", live_server.url, code, "codex"], input=script.read_bytes(), capture_output=True,
                              env={**os.environ, "CODEX_HOME": tmp_path.as_posix(), "COMPUTERNAME": "实验室电脑", "NO_PROXY": "*"})
        return done.returncode, (done.stdout + done.stderr).decode()

    code = keys.new_code(student_a)
    first, again = run(keys.new_code(student_a)), run(code)
    written = tomllib.loads(config.read_text("utf-8"))  # the same table twice would fail here, and in Codex
    phase = written["mcp_servers"].pop("phase")
    assert first == again == (0, f"已接入：{student_a.display_name}\n")
    assert written == {"model": "我的", "mcp_servers": {"other": {"args": ["[a]"]}}}
    assert phase["url"] == f"{live_server.url}/api/mcp/"
    row = AgentKey.objects.get()
    assert row.computer == "实验室电脑" and row.seen_at and row.digest == keys.digest(phase["http_headers"]["Authorization"][7:])
    before = config.read_bytes()
    assert run(code)[0] == 1 and config.read_bytes() == before  # a used code changes nothing


def test_a_code_ends_with_the_password_it_was_made_with(client, student_a):
    code = keys.new_code(student_a)
    student_a.set_password(PASSWORD)
    student_a.save()
    assert client.post("/api/agent/connect/", {"code": code, "client": "codex", "computer": "PC"}, secure=True).status_code == 400


def test_connecting_again_replaces_and_others_cannot_end_it(api, client, student_a, student_b):
    old, other = connect(client, student_a), connect(client, student_a, computer="Laptop")
    new = connect(client, student_a)
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert [send(client, t, ping).status_code for t in (old, other, new)] == [401, 200, 200]
    row = AgentKey.objects.get(computer="Laptop")
    assert api(student_b).delete(f"/api/agent/connections/{row.pk}/", secure=True).status_code == 404
    assert api(student_a).delete(f"/api/agent/connections/{row.pk}/", secure=True).status_code == 204
    assert send(client, other, ping).status_code == 401


@pytest.mark.parametrize("change", ["password", "email", "two_factor", "off_and_on", "initial_password", "group", "expiry", "module"])
def test_what_ends_a_key_and_its_file_tokens(client, week, advisor, other_group, change):
    token = connect(client, advisor)
    text, _ = use(client, token, "download_weekly_reports", week_start=str(this_monday()))
    signed = re.search(r"Bearer (\S+?)\"", text["commands"]["bash"])[1]

    def works():
        ping = send(client, token, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200
        link = client.get("/api/agent/files/week/", secure=True, headers={"Authorization": f"Bearer {signed}"}).status_code == 200
        assert ping == link
        return ping

    assert works()
    if change == "password":
        advisor.set_password(PASSWORD)
    elif change == "email":
        advisor.email = "new@example.edu"
    elif change == "two_factor":
        advisor.totp_enabled_at = timezone.now()
    elif change == "off_and_on":
        advisor.is_active = False
        advisor.save()
        advisor.is_active = True
    elif change == "initial_password":
        advisor.must_change_password = True
    elif change == "group":
        advisor.group = other_group
    elif change == "expiry":
        AgentKey.objects.update(expires_at=timezone.now())
    else:
        switch("agent")
    advisor.save()
    assert not works()


def test_what_does_not_end_a_key(client, student_a):
    student_a.email = "a@example.edu"
    student_a.save()
    token = connect(client, student_a)
    student_a.email_verified_at = timezone.now()  # the same address, as the red dot asks
    student_a.username = "corrected"
    student_a.save()
    assert send(client, token, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200


def test_a_file_token_ends_by_itself(client, week, advisor, monkeypatch):
    text, _ = use(client, connect(client, advisor), "download_weekly_reports", week_start=str(this_monday()))
    signed = {"Authorization": "Bearer " + re.search(r"Bearer (\S+?)\"", text["commands"]["bash"])[1]}
    now = time.time()
    for later, status in ((keys.FILE_SECONDS - 60, 200), (keys.FILE_SECONDS + 5, 404)):
        monkeypatch.setattr(signing.time, "time", lambda: now + later)
        assert client.get("/api/agent/files/week/", secure=True, headers=signed).status_code == status


def test_switch_and_role_decide_which_tools_there_are(client, student_a, advisor):
    student, teacher = connect(client, student_a), connect(client, advisor)
    assert "my_weekly_reports" in names(client, student) and "group_weekly_reports" not in names(client, student)
    assert "group_weekly_reports" in names(client, teacher) and "my_weekly_reports" not in names(client, teacher)
    assert rpc(client, student, "tools/call", {"name": "group_weekly_reports", "arguments": {}})["error"]["code"] == -32602
    switch("reports")
    assert not {n for n in names(client, teacher) if "weekly" in n}
    assert "error" in rpc(client, teacher, "tools/call", {"name": "group_weekly_reports", "arguments": {"week_start": "2026-12-14"}})


# ---- weekly reports

def test_no_tool_of_the_advisor_returns_what_a_student_wrote(client, week, advisor):
    package = ReportPackage.objects.first()
    ReportPackage.objects.update(topics=["机密题目"], direction="机密方向", notes=["机密备注"])
    WeeklyReport.objects.update(goals="机密目标", done="机密完成", findings="机密发现", next_plan="机密计划")
    token = connect(client, advisor)
    monday = str(this_monday())
    answers = [
        use(client, token, "group_weekly_reports", week_start=monday),
        use(client, token, "download_weekly_reports", week_start=monday),
        use(client, token, "comment_on_weekly_report", report=package.report_id, package=package.pk, content="看过了"),
        use(client, token, "remind_missing_weekly_reports", week_start=monday),
    ]
    assert not any(error for _, error in answers), answers
    assert "机密" not in json.dumps(answers, ensure_ascii=False)
    assert WeeklyReport.objects.get(pk=package.report_id).status == "reviewed"


def test_only_unread_and_no_file(client, week, advisor, student_a, student_b):
    token, monday = connect(client, advisor), str(this_monday())
    WeeklyReport.objects.filter(owner=student_a).update(status="reviewed")
    assert use(client, token, "download_weekly_reports", week_start=monday, only_unread=True)[0]["files"] == 1
    ReportPackage.objects.get(report__owner=student_a).file.delete(save=True)
    text, _ = use(client, token, "download_weekly_reports", week_start=monday)
    assert (text["files"], text["no_file"]) == (1, [student_a.display_name])
    WeeklyReport.objects.update(status="reviewed")
    text, error = use(client, token, "download_weekly_reports", week_start=monday, only_unread=True)
    assert error and "没有未看的" in text  # not "deleted after 15 days"


def test_a_comment_needs_the_package_it_is_about(client, week, advisor):
    token, package = connect(client, advisor), ReportPackage.objects.first()
    for given in ({}, {"package": package.pk + 1000}):
        assert use(client, token, "comment_on_weekly_report", report=package.report_id, content="看过了", **given)[1]
    assert not package.report.feedback.exists()
    package.delete()  # a report from before packages has none
    text, error = use(client, token, "comment_on_weekly_report", report=package.report_id, package=None, content="看过了")
    assert not error and text["status"] == "reviewed"


def test_advisor_downloads_the_week(client, week, advisor, student_a, student_b):
    long = f"{student_b.username}_{'超' * 200}.zip"
    ReportPackage.objects.filter(report__owner=student_b).update(name=long[:200] + ".zip")
    token = connect(client, advisor)
    text, _ = use(client, token, "download_weekly_reports", week_start=str(this_monday()))
    for command in text["commands"].values():
        assert f'"<文件夹>/{text["due"]}"' in command  # each week in its own folder
    signed = {"Authorization": f"Bearer {re.search(r'Bearer (\S+?)\"', text['commands']['bash'])[1]}"}
    config = client.get("/api/agent/files/week/", secure=True, headers=signed).content.decode()
    outputs = re.findall(r'^output = "([^"]*)"$', config, re.M)
    assert len(outputs) == 2 and all(len(name.encode()) < 250 for name in outputs), outputs
    assert all(any(s.username in name for s in (student_a, student_b)) for name in outputs)
    ReportPackage.objects.filter(report__owner=student_a).update(name="同名.zip")
    ReportPackage.objects.exclude(report__owner=student_a).update(name='同名".zip')
    token = connect(client, advisor)
    text, _ = use(client, token, "download_weekly_reports", week_start=str(this_monday()))
    assert (text["files"], text["no_file"]) == (2, [])
    signed = {"Authorization": f"Bearer {re.search(r'Bearer (\S+?)\"', text['commands']['powershell'])[1]}"}
    config = client.get("/api/agent/files/week/", secure=True, headers=signed).content.decode()
    outputs = re.findall(r'^output = "([^"]*)"$', config, re.M)
    assert sorted(outputs) == sorted([f"{student_a.display_name}_同名.zip", f"{student_b.display_name}_同名_.zip"])
    got = [b"".join(client.get(path, secure=True, headers=signed).streaming_content)
           for path in re.findall(r'^url = "https?://[^/]+(/[^"]+)"$', config, re.M)]
    assert sorted(got) == sorted(week.values())
    assert set(WeeklyReport.objects.values_list("status", flat=True)) == {"submitted"}  # downloading is not reading
    other = ReportPackage.objects.first()
    narrow = keys.sign(AgentKey.objects.get(), "packages", week=str(this_monday()), ids=[other.pk + 1000])
    assert client.get(f"/api/agent/files/packages/{other.pk}/", secure=True, headers={"Authorization": f"Bearer {narrow}"}).status_code == 404
    assert client.get("/api/agent/files/template/", secure=True, headers=signed).status_code == 404  # another kind


def test_student_hands_in_and_replaces(client, student_a):
    token, monday = connect(client, student_a), str(this_monday())

    def upload(signed, week_start=monday):
        return client.post("/api/agent/files/weekly-report/", {"week_start": week_start, "file": zipped({PPT: b"x" * 50})},
                           secure=True, headers={"Authorization": f"Bearer {signed}"})

    def link(**more):
        text, error = use(client, token, "hand_in_weekly_report", week_start=monday, **more)
        return text if error else re.search(r"Bearer (\S+?)\"", text["commands"]["bash"])[1]

    assert use(client, token, "my_weekly_reports")[0]["this_week_handed_in"] is False
    first = link()
    assert upload(first, str(this_monday() - timedelta(days=7))).status_code == 400
    assert upload(first).status_code == 200
    report = WeeklyReport.objects.get()
    assert report.owner == student_a and report.week_start == this_monday()
    assert report.history.first().history_user == student_a
    assert upload(first).status_code == 409  # the same command run twice
    assert "replace=true" in link()
    assert upload(link(replace=True)).status_code == 200
    mine, _ = use(client, token, "my_weekly_reports")
    assert mine["count"] == 1 and mine["items"][0]["status"] == "submitted" and mine["this_week_handed_in"] is True


def test_a_missing_name_is_not_replaced_by_the_login_name(client, week, advisor, student_a):
    student_a.name = ""
    student_a.save()
    text, _ = use(client, connect(client, advisor), "group_weekly_reports", week_start=str(this_monday()))
    members = {row["member"] for row in text["reports"]}
    assert f"成员 {student_a.pk}" in members and student_a.username not in members
