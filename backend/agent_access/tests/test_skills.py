"""Shared skills: published on the site, read and fetched by a member's client."""
import io
import tarfile
import zipfile

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile

from agent_access import keys, skills
from agent_access.models import AgentKey, Skill, SkillVersion
from conftest import make_user
from core.models import AdminEvent

from .test_agent import connect, names, opened, rpc, switch, use  # noqa: F401

pytestmark = pytest.mark.django_db
URL = "/api/agent/skills/"
NAME = "phase-weekly-ppt"
SCRIPT, PICTURE = b"print('\xe5\x91\xa8\xe6\x8a\xa5')\r\n", b"\x89PNG\xff"


def folder(files, method=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as z:
        for name, data in files.items() if isinstance(files, dict) else files:
            z.writestr(name, data)
    return SimpleUploadedFile("folder.zip", out.getvalue())


def content(**changed):
    return {"name": NAME, "description": '按老师的要求写周报 "PPT"', "text": "# 写周报\n\n运行 `scripts/make.py`。\n", **changed}


@pytest.fixture
def skill(api, manager):
    response = api(manager).post(URL, content(file=folder({"scripts/make.py": SCRIPT, "模板/校徽.png": PICTURE})))
    assert response.status_code == 201, response.content
    return response.json()


def fetch(client, command):
    """What the command in the answer brings to the member's computer."""
    token = command.split("Bearer ")[1].split('"')[0]
    return client.get("/api/agent/files/skill/", secure=True, headers={"Authorization": f"Bearer {token}"})


def opened_package(response):
    with tarfile.open(fileobj=io.BytesIO(b"".join(response.streaming_content)), mode="r:gz") as tar:
        return {entry.name: tar.extractfile(entry).read() for entry in tar}


def test_a_member_reads_and_fetches_what_a_manager_published(client, student_a, skill):
    token = connect(client, student_a)
    listed = use(client, token, "list_group_skills")[0]
    assert [(i["name"], i["version"], i["files"]) for i in listed["items"]] == [(NAME, 1, 2)]
    assert listed["items"][0]["updated_at"].endswith("+08:00")  # the client is told that times are Beijing's
    answer, error = use(client, token, "read_group_skill", skill=NAME)
    assert not error and answer["text"] == content()["text"] and "next_offset" not in answer
    assert [f["name"] for f in answer["files"]] == ["scripts/make.py", "模板/校徽.png"]
    for command in answer["commands"].values():
        assert f'"{answer["folder"]}"' in command and "tar -xzf skill.tar.gz" in command
    package = opened_package(fetch(client, answer["commands"]["bash"]))
    assert list(package)[-1] == "SKILL.md"  # by it the client knows that the folder is complete
    assert package.pop("SKILL.md").decode() == (
        f'---\nname: {NAME}\ndescription: "按老师的要求写周报 \\"PPT\\""\n---\n\n' + content()["text"])
    assert package == {"scripts/make.py": SCRIPT, "模板/校徽.png": PICTURE}
    assert use(client, token, "read_group_skill", skill=NAME, file="scripts/make.py")[0]["text"] == SCRIPT.decode()
    for arguments, said in [({"skill": "phase-none"}, "list_group_skills"), ({"skill": NAME, "file": "x.py"}, "没有这个文件"),
                            ({"skill": NAME, "file": "模板/校徽.png"}, "commands")]:
        text, error = use(client, token, "read_group_skill", **arguments)
        assert error and said in text


def test_a_long_text_comes_in_parts_that_fit_together(client, api, manager, student_a):
    text = "".join(f"{n} 步\n" for n in range(9000))
    assert api(manager).post(URL, content(text=text)).status_code == 201
    token, got, offset = connect(client, student_a), "", 0
    while offset is not None:
        answer = use(client, token, "read_group_skill", skill=NAME, offset=offset)[0]
        assert len(answer["text"].encode()) < 40_000 and "commands" not in answer  # nothing beside the text to fetch
        got, offset = got + answer["text"], answer.get("next_offset")
    assert got == text


def test_only_managers_publish_and_groups_stay_apart(client, api, student_a, advisor, other_manager, other_advisor, skill):
    path = f"{URL}{skill['id']}/"
    member, stranger = api(student_a), api(other_manager)
    assert member.get(URL).json()[0]["name"] == NAME and member.get(path).json()["text"] == content()["text"]
    for reader in (member, api(advisor)):
        assert reader.get(path).status_code == 200
        assert [reader.post(URL, content(name="phase-x")).status_code, reader.post(f"{path}versions/", content()).status_code,
                reader.delete(path).status_code] == [403, 403, 403]
    assert stranger.get(URL).json() == []
    assert [stranger.get(path).status_code, stranger.post(f"{path}versions/", content()).status_code,
            stranger.post(f"{path}versions/", {"restore": 1}).status_code, stranger.delete(path).status_code] == [404] * 4
    assert stranger.post(URL, content()).status_code == 201  # the same name in another group
    outside = connect(client, other_advisor)
    assert use(client, outside, "read_group_skill", skill=NAME)[0]["version"] == 1 and len(use(client, outside, "list_group_skills")[0]["items"]) == 1
    switch("agent")
    assert member.get(URL).status_code == 404 and member.get(URL).json()["code"] == "module_disabled"


def test_every_change_is_a_version_and_an_earlier_one_comes_back(client, api, manager, student_a, skill):
    boss, path = api(make_user("mgr2", manager.group, is_manager=True)), f"{URL}{skill['id']}/versions/"
    token = connect(client, student_a)
    first = use(client, token, "read_group_skill", skill=NAME)[0]["commands"]["bash"]
    second = boss.post(path, content(text="第二版")).json()
    assert (second["version"], second["text"], len(second["files"])) == (2, "第二版", 2)  # the other files stay
    read = use(client, token, "read_group_skill", skill=NAME)[0]
    assert (read["version"], read["text"]) == (2, "第二版") and boss.get(URL).json()[0]["version"] == 2
    third = boss.post(path, content(text="第三版", file=folder({}))).json()
    assert (third["version"], third["files"]) == (3, [])
    fourth = boss.post(path, {"restore": 1}).json()
    assert (fourth["version"], fourth["text"], fourth["files"]) == (4, skill["text"], skill["files"])
    assert [(v["number"], v["author"]) for v in fourth["versions"]] == [(4, "mgr2"), (3, "mgr2"), (2, "mgr2"), (1, "mgr")]
    assert boss.post(path, {"restore": 9}).status_code == 404
    package = opened_package(fetch(client, use(client, token, "read_group_skill", skill=NAME)[0]["commands"]["bash"]))
    assert package["scripts/make.py"] == SCRIPT
    assert fetch(client, first).status_code == 200  # the version it was given for


def test_ops_manage_every_group_in_its_own_place(client, api, ops, manager, advisor, student_a, other_manager, skill):
    mine, theirs = (f"/api/system/groups/{user.group_id}/skills/" for user in (manager, other_manager))
    for user in (student_a, advisor, manager):
        assert api(user).get(mine).status_code == 403 and api(user).post(mine, content(name="phase-x")).status_code == 403
        assert api(user).delete(f"{mine}{skill['id']}/").status_code == 403
    boss = api(ops)
    assert [i["name"] for i in boss.get(mine).json()] == [NAME] and boss.get(theirs).json() == []
    # A skill opens only at its own group's address, so what the page shows and what it changes are the same group's.
    assert [boss.get(f"{theirs}{skill['id']}/").status_code, boss.delete(f"{theirs}{skill['id']}/").status_code,
            boss.post(f"{theirs}{skill['id']}/versions/", {"restore": 1}).status_code,
            boss.get("/api/system/groups/0/skills/").status_code] == [404] * 4
    assert boss.post(f"{mine}{skill['id']}/versions/", content(text="运维改的")).json()["version"] == 2
    created = boss.post(theirs, content(file=folder({"a.txt": b"1"})))
    assert created.status_code == 201 and created.json()["author"] == "运维"
    read = use(client, connect(client, student_a), "read_group_skill", skill=NAME)[0]
    assert (read["version"], read["text"]) == (2, "运维改的")
    assert api(other_manager).delete(f"{URL}{created.json()['id']}/").status_code == 204
    log = AdminEvent.objects.filter(action="skill").order_by("pk").values_list("actor_id", "group_id", "changes")
    assert list(log) == [(who.pk, where.group_id, [{"field": NAME, "old": old, "new": new}]) for who, where, old, new in [
        (manager, manager, None, "第 1 版"), (ops, manager, "第 1 版", "第 2 版"),
        (ops, other_manager, None, "第 1 版"), (other_manager, other_manager, "第 1 版", "已删除")]]


def test_a_skill_published_again_after_deleting_gets_its_own_folder(client, api, manager, student_a, skill):
    token, boss = connect(client, student_a), api(manager)
    before = use(client, token, "read_group_skill", skill=NAME)[0]
    boss.delete(f"{URL}{skill['id']}/")
    assert boss.post(URL, content(text="一\r\n二", file=folder({"scripts/make.py": b"new"}))).status_code == 201
    now = use(client, token, "read_group_skill", skill=NAME)[0]
    assert now["version"] == before["version"] == 1 and now["folder"] != before["folder"]
    assert now["text"] == "一\n二"  # as a browser sends it


def test_deleting_takes_the_files_and_ends_the_links(client, api, manager, student_a, skill, django_capture_on_commit_callbacks):
    token = connect(client, student_a)
    command = use(client, token, "read_group_skill", skill=NAME)[0]["commands"]["bash"]
    stored = SkillVersion.objects.get().file.name
    assert default_storage.exists(stored)
    with django_capture_on_commit_callbacks(execute=True):
        assert api(manager).delete(f"{URL}{skill['id']}/").status_code == 204
    assert not Skill.objects.exists() and not default_storage.exists(stored)
    assert fetch(client, command).status_code == 404 and use(client, token, "read_group_skill", skill=NAME)[1]


def test_a_link_opens_one_skill_and_ends_with_its_client(client, student_a, other_advisor, skill):
    command = use(client, connect(client, student_a), "read_group_skill", skill=NAME)[0]["commands"]["bash"]
    connect(client, other_advisor)
    version = SkillVersion.objects.get().pk
    mine, theirs = (AgentKey.objects.get(member=user) for user in (student_a, other_advisor))
    for token in (keys.sign(mine, "template", version=version), keys.sign(theirs, "skill", version=version), ""):
        assert fetch(client, f'Bearer {token}"').status_code == 404
    assert fetch(client, command).status_code == 200
    AgentKey.objects.all().delete()
    assert fetch(client, command).status_code == 404


@pytest.mark.parametrize("name", ["../x.py", "/x.py", "a/../../x", "C:/x", "a//b", "con.txt", "a/NUL", "x ", "a./b", "a\nb", "skill.md", "x" * 201])
def test_names_that_could_land_elsewhere_are_refused(api, manager, name):
    response = api(manager).post(URL, content(file=folder({name: b"x"})))
    assert response.status_code == 400 and "文件名" in response.json()["errors"]["file"][0], name
    assert not Skill.objects.exists()


def test_other_packages_that_are_refused(api, manager, monkeypatch, skill):
    boss = api(manager)
    def said(**changed):
        response = boss.post(URL, content(name="phase-other", **changed))
        assert response.status_code == 400, response.content
        return str(response.json()["errors"])
    assert "重复" in said(file=folder([("a.py", b"1"), ("A.py", b"2")]))
    assert "损坏" in said(file=SimpleUploadedFile("x.zip", b"no zip")) and "损坏" in said(file=folder({"a": b"1"}, zipfile.ZIP_LZMA))
    whole = folder({"a.txt": b"abcdefgh" * 50}).read()
    broken = bytearray(whole)
    broken[45:55] = b"\xff" * 10
    assert "损坏" in said(file=SimpleUploadedFile("x.zip", bytes(broken)))
    monkeypatch.setattr(skills, "MAX_FILES", 3)
    assert "太多" in said(file=folder({f"{n}.txt": b"" for n in range(3)}))
    monkeypatch.setattr(skills, "LIMIT", 2000)
    assert "超过" in said(file=folder({"a": b"0" * 1500, "b": b"0" * 501}))
    assert "description" in said(description="") and "text" in said(text="  ")
    for name in ("weekly-ppt", "phase", "phase-", "phase-周报", "phase-A", "phase-a--b"):
        assert "name" in boss.post(URL, content(name=name)).json()["errors"], name
    assert boss.post(URL, content()).json()["code"] == "name_taken"


def test_a_client_learns_on_connecting_which_skills_there_are(client, student_a, other_advisor, skill):
    def told(user):
        return rpc(client, connect(client, user), "initialize", {"protocolVersion": "2025-11-25"})["result"]["instructions"]
    assert f"{NAME}（按老师的要求写周报" in told(student_a) and "read_group_skill" in told(student_a)
    assert NAME not in told(other_advisor) and "共享的 skill" not in told(other_advisor)
