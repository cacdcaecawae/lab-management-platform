import base64
import hashlib
import json
import re
import time
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode

import pytest
from django.core import mail as django_mail
from django.core import signing
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import this_monday
from agent_access import keys, mcp, registry
from agent_access.models import AgentKey
from conftest import enable_mail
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


def registered(client, uri="http://127.0.0.1:7000/callback", name="Claude Code (phase)"):
    response = client.post("/api/agent/register/", {"client_name": name, "redirect_uris": [uri]}, content_type="application/json", secure=True)
    assert response.status_code == 201, response.content
    return response.json()["client_id"]


VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


def question(client, **changed):
    """What a client sends the browser with."""
    asked = {"response_type": "code", "client_id": "", "redirect_uri": "http://127.0.0.1:7000/callback", "state": "s&1",
             "code_challenge": CHALLENGE, "code_challenge_method": "S256", "resource": "https://testserver/api/mcp", **changed}
    asked["client_id"] = asked["client_id"] or registered(client)
    return {name: value for name, value in asked.items() if value is not None}


def agree(browser, asked, allow=True):
    """What the browser brings back to the client."""
    response = browser.post(f"/api/agent/authorize/?{urlencode(asked)}", {"allow": allow}, format="json", secure=True,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/159.0"})
    assert response.status_code == 200, response.content
    address, _, query = response.data["redirect"].partition("?")
    assert address == asked["redirect_uri"]
    return dict(parse_qsl(query))


def trade(client, **form):
    response = client.post("/api/agent/token/", urlencode(form), content_type="application/x-www-form-urlencoded", secure=True)
    return response.json() if response.status_code == 200 else response.json()["error"]


def spend(client, asked, code, **changed):
    return trade(client, **{"grant_type": "authorization_code", "code": code, "code_verifier": VERIFIER,
                            "client_id": asked["client_id"], "redirect_uri": asked["redirect_uri"], **changed})


def login(client, user):
    """(the tokens, the client_id) of the whole way through the browser."""
    browser, asked = APIClient(), question(client)
    browser.force_authenticate(user)
    return spend(client, asked, agree(browser, asked)["code"]), asked["client_id"]


def connect(client, user):
    return login(client, user)[0]["access_token"]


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
    assert refused.status_code == 401 and "重新登录" in refused.json()["error"]["message"]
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


# ---- the way through the browser

def test_from_the_401_to_the_list_of_clients(api, client, student_a, student_b):
    refused = client.post("/api/mcp", "{}", content_type="application/json", secure=True)  # also without the last slash
    where = re.search(r'resource_metadata="https://testserver([^"]+)"', refused["WWW-Authenticate"])[1]
    about = client.get(where, secure=True).json()
    assert about == client.get(where + "/", secure=True).json() == client.get("/.well-known/oauth-protected-resource", secure=True).json()
    assert about["resource"] == "https://testserver/api/mcp" and about["authorization_servers"] == ["https://testserver"]
    server = client.get("/.well-known/oauth-authorization-server", secure=True).json()
    assert (server["issuer"], server["code_challenge_methods_supported"]) == ("https://testserver", ["S256"])
    assert server["authorization_endpoint"] == "https://testserver/authorize"

    browser, asked = api(student_a), question(client)
    assert browser.get("/api/agent/authorize/", asked, secure=True).data == {"client": "Claude Code"}
    back = agree(browser, asked)
    assert back["state"] == "s&1" and back["iss"] == server["issuer"]
    given = spend(client, asked, back["code"])
    assert (given["token_type"], given["expires_in"]) == ("Bearer", 3600)
    listed = browser.get("/api/agent/connections/", secure=True).data
    assert [(row["client"], row["system"]) for row in listed] == [("Claude Code", "Windows")]
    assert "result" in rpc(client, given["access_token"], "ping")
    assert spend(client, asked, back["code"]) == "invalid_grant"  # once

    pk = listed[0]["id"]
    assert api(student_b).get("/api/agent/connections/", secure=True).data == []
    assert api(student_b).delete(f"/api/agent/connections/{pk}/", secure=True).status_code == 404
    assert browser.delete(f"/api/agent/connections/{pk}/", secure=True).status_code == 204
    assert not alive(client, given["access_token"])
    assert trade(client, grant_type="refresh_token", refresh_token=given["refresh_token"], client_id=asked["client_id"]) == "invalid_grant"


@pytest.mark.parametrize("uris, used", [
    (["cursor://anysphere.cursor-mcp/oauth/callback", "https://www.cursor.com/agents/mcp/oauth/callback", "http://localhost:8787/callback"],
     "cursor://anysphere.cursor-mcp/oauth/callback"),
    (["https://insiders.vscode.dev/redirect", "https://vscode.dev/redirect", "http://127.0.0.1/", "http://127.0.0.1:33418/"], "http://127.0.0.1:51234/"),
])
def test_clients_that_also_name_a_website(api, client, student_a, uris, used):
    """What Cursor 3.15 and VS Code register. Their websites get no answer, the program on this computer does."""
    given = client.post("/api/agent/register/", {"client_name": "x", "redirect_uris": uris}, content_type="application/json", secure=True).json()
    assert given["redirect_uris"] == [uri for uri in uris if not uri.startswith("https:")]
    browser = api(student_a)
    for site in [uri for uri in uris if uri.startswith("https:")] + ["cursor://evil/oauth/callback", used + "/x"]:
        asked = question(client, client_id=given["client_id"], redirect_uri=site)
        assert browser.post(f"/api/agent/authorize/?{urlencode(asked)}", {"allow": True}, format="json", secure=True).status_code == 400, site
    asked = question(client, client_id=given["client_id"], redirect_uri=used)
    assert alive(client, spend(client, asked, agree(browser, asked)["code"])["access_token"])


def alive(client, token):
    return send(client, token, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 200


def test_no_answer_leaves_this_computer(api, client, student_a):
    for uri in ("https://127.0.0.1/callback", "http://127.0.0.1.evil.example/", "http://evil.example/callback", "http://localhost@evil.example/",
                "http://127.0.0.1:7000\\@evil.example/", "http://localhost:7000/callback?next=1", "http://localhost:7000/#x",
                "http://localhost:7000/callback\n", "javascript:alert(1)", "", None, 7,
                "cursor://evil.example/oauth/callback", "cursor://anysphere.cursor-mcp/oauth/callback?next=1"):
        response = client.post("/api/agent/register/", {"client_name": "x", "redirect_uris": [uri]}, content_type="application/json", secure=True)
        assert (response.status_code, response.json()["error"]) == (400, "invalid_redirect_uri"), uri
    for body in ("{", "[]", "{}", '{"redirect_uris": "http://localhost/"}', '{"redirect_uris": []}'):
        assert client.post("/api/agent/register/", body, content_type="application/json", secure=True).status_code == 400
    browser, known = api(student_a), registered(client)
    assert client.post("/api/agent/register/", {"redirect_uris": ["http://localhost/"] * 6}, content_type="application/json", secure=True).status_code == 400
    for changed in ({"redirect_uri": "http://evil.example/callback"}, {"redirect_uri": "http://127.0.0.1:7000/elsewhere"},
                    {"redirect_uri": "http://localhost:7000/callback"}, {"client_id": known + "x"}, {"client_id": "unknown"},
                    {"code_challenge": None}, {"code_challenge_method": "plain"}, {"code_challenge_method": None},
                    {"response_type": "token"}, {"resource": "https://elsewhere.example/api/mcp"}):
        asked = question(client, **{"client_id": known, **changed})
        assert browser.get("/api/agent/authorize/", asked, secure=True).status_code == 400, changed
        assert browser.post(f"/api/agent/authorize/?{urlencode(asked)}", {"allow": True}, format="json", secure=True).status_code == 400
    # The next login of the same client listens on another port.
    assert "code" in agree(browser, question(client, client_id=known, redirect_uri="http://127.0.0.1:7999/callback"))


def test_the_address_is_the_one_members_know(client, monkeypatch):
    """Codex refuses a server whose address is not the one it was given."""
    for setting, wanted in (("https://lab.example.edu", "https://lab.example.edu"), ("http://lab.example.edu", "https://testserver")):
        monkeypatch.setenv("SITE_URL", setting)
        assert client.get("/.well-known/oauth-authorization-server", secure=True).json()["issuer"] == wanted
        assert f'"{wanted}/.well-known/' in client.post("/api/mcp", "{}", content_type="application/json", secure=True)["WWW-Authenticate"]


def test_only_a_clear_yes_is_one(api, client, student_a):
    for allow in (False, None, "true", 1):
        back = agree(api(student_a), question(client), allow)
        assert back["error"] == "access_denied" and "code" not in back
    assert client.post(f"/api/agent/authorize/?{urlencode(question(client))}", {"allow": True}, secure=True).status_code == 403


@pytest.mark.parametrize("changed", [{"code_verifier": "w" * 50}, {"code_verifier": ""}, {"client_id": "another"},
                                     {"redirect_uri": "http://127.0.0.1:7001/callback"}])
def test_a_code_belongs_to_the_client_that_asked(api, client, student_a, changed):
    asked = question(client)
    code = agree(api(student_a), asked)["code"]
    if "client_id" in changed:
        changed = {"client_id": registered(client, "http://127.0.0.1:7001/callback")}
    assert spend(client, asked, code, **changed) == "invalid_grant"
    assert spend(client, asked, code) == "invalid_grant"  # a failed try ends it too
    assert not AgentKey.objects.exists()


def test_a_code_ends_after_a_minute_and_with_the_account_it_was_made_for(api, client, student_a, monkeypatch):
    asked = question(client)
    codes = [agree(api(student_a), asked)["code"] for _ in range(2)]
    later = timezone.now() + timedelta(seconds=keys.CODE_SECONDS + 5)
    with monkeypatch.context() as clock:
        clock.setattr("django.core.cache.backends.db.tz_now", lambda: later)
        assert spend(client, asked, codes[0]) == "invalid_grant"
    student_a.set_password(PASSWORD)
    student_a.save()
    assert spend(client, asked, codes[1]) == "invalid_grant"


def test_who_may_not_agree(api, client, student_a):
    assert "agent" not in modules.defaults()  # ops turns it on
    asked = question(client)
    code = agree(api(student_a), asked)["code"]
    student_a.is_superuser = True
    student_a.save()
    for path in ("connections/", f"authorize/?{urlencode(asked)}"):
        assert api(student_a).get(f"/api/agent/{path}", secure=True).status_code == 404
    assert spend(client, asked, code) == "invalid_grant"


def test_plain_http_gives_nothing(api, client, student_a):
    asked = question(client)
    assert api(student_a).get("/api/agent/authorize/", asked).status_code == 403
    assert client.post("/api/agent/register/", {"redirect_uris": ["http://localhost/"]}, content_type="application/json").status_code == 400
    assert client.post("/api/agent/token/", {"grant_type": "refresh_token"}).status_code == 400


def test_odd_input_is_refused_not_an_error(api, client, student_a):
    deep, token = "[" * 200_000, connect(client, student_a)
    for body in (deep, "[1]", "5"):
        assert client.post("/api/agent/register/", body, content_type="application/json", secure=True).status_code == 400
    assert client.post("/api/agent/token/", {"grant_type": "refresh_token"}, secure=True).status_code == 400  # multipart
    for body in (deep, '{"jsonrpc": "2.0", "id": "\\ud800", "method": "ping"}'):
        assert send(client, token, body).status_code == 400
    for body in ([], "x", None, 3):
        response = api(student_a).post(f"/api/agent/authorize/?{urlencode(question(client))}", body, format="json", secure=True)
        assert "access_denied" in response.data["redirect"]


def test_the_member_is_told_by_mail(api, client, student_a, django_capture_on_commit_callbacks):
    enable_mail()
    student_a.email, student_a.email_verified_at = "a@example.edu", timezone.now()
    student_a.save()
    with django_capture_on_commit_callbacks(execute=True):
        login(client, student_a)
    [message] = django_mail.outbox
    assert message.to == ["a@example.edu"] and "Claude Code（Windows）已接入" in message.body


# ---- tokens

def test_nothing_in_the_database_or_the_log_is_a_token(client, student_a, caplog):
    caplog.set_level("INFO")
    given, _ = login(client, student_a)
    use(client, given["access_token"], "my_profile")
    row = json.dumps(list(AgentKey.objects.values()), default=str)
    for token in (given["access_token"], given["refresh_token"]):
        assert token not in row and token not in caplog.text


def test_each_token_is_good_for_one_thing(client, week, advisor):
    given, client_id = login(client, advisor)
    text, _ = use(client, given["access_token"], "download_weekly_reports", week_start=str(this_monday()))
    file = re.search(r"Bearer (\S+?)\"", text["commands"]["bash"])[1]
    assert [alive(client, t) for t in (given["access_token"], given["refresh_token"], file, "", "x" * 43)] == [True] + [False] * 4
    for token in (given["access_token"], file, "", "x"):
        assert trade(client, grant_type="refresh_token", refresh_token=token, client_id=client_id) == "invalid_grant"
    for token in (given["access_token"], given["refresh_token"]):
        assert client.get("/api/agent/files/week/", secure=True, headers={"Authorization": f"Bearer {token}"}).status_code == 404
    assert trade(client, grant_type="password") == "unsupported_grant_type"
    assert trade(client, grant_type="refresh_token", refresh_token=given["refresh_token"], client_id=client_id,
                 resource="https://elsewhere.example/api/mcp") == "invalid_target"


def at(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)
    monkeypatch.setattr(signing.time, "time", moment.timestamp)


def test_an_access_token_lasts_an_hour_and_ninety_idle_days_end_everything(client, student_a, monkeypatch):
    given, client_id = login(client, student_a)
    start = timezone.now()

    def renewed(token):
        return trade(client, grant_type="refresh_token", refresh_token=token, client_id=client_id)

    at(monkeypatch, start + timedelta(minutes=59))
    assert alive(client, given["access_token"])
    at(monkeypatch, start + timedelta(minutes=61))
    assert not alive(client, given["access_token"])
    for days in (80, 160):  # in use all along: no second login
        at(monkeypatch, start + timedelta(days=days))
        given = renewed(given["refresh_token"])
        assert alive(client, given["access_token"])
    at(monkeypatch, start + timedelta(days=160 + 91))
    assert renewed(given["refresh_token"]) == "invalid_grant"


def test_two_terminals_may_renew_at_once(client, student_a, monkeypatch):
    first, client_id = login(client, student_a)
    start = timezone.now()

    def renewed(tokens):
        return trade(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)

    one, two = renewed(first), renewed(first)
    at(monkeypatch, start + timedelta(seconds=50))
    three = renewed(first)  # its answer was lost the first time
    assert [alive(client, t["access_token"]) for t in (one, two, three)] == [True] * 3
    assert alive(client, renewed(one)["access_token"]) and alive(client, renewed(two)["access_token"])


def test_an_old_copy_ends_the_login_even_when_the_new_tokens_were_never_used(client, student_a, monkeypatch):
    member, client_id = login(client, student_a)
    start = timezone.now()

    def renewed(tokens):
        return trade(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"], client_id=client_id)

    at(monkeypatch, start + timedelta(minutes=50))
    thief = renewed(member)
    assert alive(client, member["access_token"])  # what the thief goes on using, to stay unnoticed
    at(monkeypatch, start + timedelta(minutes=61))
    assert renewed(member) == "invalid_grant"
    assert not alive(client, thief["access_token"]) and renewed(thief) == "invalid_grant"
    assert not AgentKey.objects.exists()


def test_a_refresh_token_belongs_to_its_client(client, student_a):
    given, client_id = login(client, student_a)
    form = {"grant_type": "refresh_token", "refresh_token": given["refresh_token"]}
    assert trade(client, **form, client_id=registered(client, name="Codex")) == "invalid_grant"
    assert "access_token" in trade(client, **form, client_id=client_id)


def test_signing_out_in_the_client_ends_only_that_one(client, student_a):
    (one, _), (two, _), (three, _) = (login(client, student_a) for _ in range(3))
    for token in (one["refresh_token"], two["access_token"], "nothing", ""):
        assert client.post("/api/agent/revoke/", {"token": token}, secure=True).status_code == 200
    assert [alive(client, t["access_token"]) for t in (one, two, three)] == [False, False, True]


@pytest.mark.parametrize("change", ["password", "email", "two_factor", "off_and_on", "initial_password", "group", "expiry", "module"])
def test_what_ends_a_login_and_its_file_tokens(client, week, advisor, other_group, change):
    given, client_id = login(client, advisor)
    token = given["access_token"]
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
    assert trade(client, grant_type="refresh_token", refresh_token=given["refresh_token"], client_id=client_id) == "invalid_grant"


def test_what_does_not_end_a_login(client, student_a):
    student_a.email = "a@example.edu"
    student_a.save()
    token = connect(client, student_a)
    student_a.email_verified_at = timezone.now()  # the same address, as the red dot asks
    student_a.username = "corrected"
    student_a.save()
    assert alive(client, token)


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
    narrow = keys.sign(AgentKey.objects.first(), "packages", week=str(this_monday()), ids=[other.pk + 1000])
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
