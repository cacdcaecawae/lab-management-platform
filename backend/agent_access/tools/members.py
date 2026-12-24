"""Who is in the group and what they work on. Login names (student numbers), mail, phone and WeChat are never returned."""
from collections import Counter

from rest_framework import serializers

from core import modules
from core.permissions import is_manager

from ..registry import paged, pick, tool

KINDS = {
    "advisor": "导师", "postdoc": "博士后", "phd": "博士生", "master": "硕士生", "undergraduate": "本科生",
    "assistant": "科研助理", "student": "学生", "other": "其他",
}
STATUSES = {"active": "在籍", "graduated": "已毕业", "disabled": "已停用"}


def kind(row):
    return "advisor" if row["role"] == "advisor" else row["identity"] or row["role"]


def person(row):
    return {
        **pick(row, "enrollment_year", "research_direction", "tags", member="id", status="member_status"),
        "name": row["name"] or f"成员 {row['id']}", "kind": KINDS.get(kind(row), kind(row)),
        "identity": KINDS.get(row["identity"], ""),  # an advisor may be a postdoc as well
        "roles": [label for flag, label in (("is_manager", "管理员"), ("is_approver", "终审人")) if row[flag]],
    }


@tool("本人在平台上的身份：姓名、课题组、角色、研究方向，以及现在开放了哪些功能。")
def my_profile(site):
    me = site.get("/api/auth/me/")
    return {**pick(me, "name", "enrollment_year", "research_direction", member="id", group="group.name"),
            "kind": KINDS.get(kind(me), kind(me)),
            "roles": [label for flag, label in (("is_manager", "管理员"), ("is_approver", "终审人")) if me[flag]],
            "open_modules": [modules.MODULES[key] for key in me["modules"]]}


@tool("按姓名、研究方向、身份或入学年份找组内成员，例如谁在做复合材料、有哪些博士生。研究方向是本人填的，"
      "搜不到时换近义词或英文再试一次。", module="members", args={
          "search": serializers.CharField(required=False, max_length=50, help_text="姓名或研究方向里的一个词"),
          "kind": serializers.ChoiceField(KINDS, required=False, help_text="、".join(f"{k}={v}" for k, v in KINDS.items()) + "。student 包括基础角色为学生的所有人"),
          "year": serializers.IntegerField(required=False, min_value=1950, max_value=2100, help_text="入学年份"),
          "status": serializers.ChoiceField(STATUSES, required=False, help_text="默认 active（在籍）"),
          "page": serializers.IntegerField(required=False, min_value=1, help_text="每页 30 人，从 1 开始"),
      })
def find_members(site, search=None, kind=None, year=None, status="active", page=1):
    role, identity = (kind, None) if kind in ("advisor", "student", "other", None) else (None, kind)
    data = site.get("/api/members/", search=search, role=role, identity=identity, year=year, status=status, page=page, page_size=30)
    return paged(data, page, [person(r) for r in data["results"]])


@tool("一位成员的情况：身份、研究方向，参加的进行中的项目和正式成果。", module="members",
      args={"member": serializers.IntegerField(min_value=1, help_text="成员编号，来自 find_members")})
def get_member(site, member):
    result, enabled = person(site.get(f"/api/members/{member}/")), modules.for_user(site.user)
    if "projects" in enabled:
        data = site.get("/api/projects/", status="active", page_size=100)
        result["projects"] = [{**pick(p, "name", "stage", project="id"), "leads": p["leader"]["id"] == member}
                              for p in data["results"] if member in (p["leader"]["id"], *(m["id"] for m in p["members"]))]
    if "achievements" in enabled:
        data = site.get("/api/achievements/", status="formal", member=member, page_size=5)
        result["achievements_count"] = data["count"]
        result["latest_achievements"] = [pick(a, "type", "title", "date", "status") for a in data["results"]]
    return result


@tool("全组人员概况：在籍人数、各类人数、各年级人数，谁是导师、管理员和终审人。", module="members")
def group_summary(site):
    people, page = [], 1
    while page:
        data = site.get("/api/members/", status="active", page_size=100, page=page)
        people += [person(r) for r in data["results"]]
        page = page + 1 if data["next"] else None
    return {
        "active": len(people), "by_kind": Counter(p["kind"] for p in people),
        "by_enrollment_year": Counter(str(p["enrollment_year"]) for p in people if p["enrollment_year"]),
        "advisors": [p["name"] for p in people if p["kind"] == KINDS["advisor"]],
        "managers": [p["name"] for p in people if "管理员" in p["roles"]],
        "approvers": [p["name"] for p in people if "终审人" in p["roles"]],
        **{status: site.get("/api/members/", status=status, page_size=1)["count"] for status in ("graduated", "disabled")},
    }


@tool("等待审核的注册申请：姓名和申请时间。姓名是申请人自己填的。通过或拒绝要在网页的成员页操作。",
      module="members", when=is_manager)
def list_signup_requests(site):
    return {"waiting": [pick(r, "name", applied_at="date_joined") for r in site.get("/api/members/pending/")]}
