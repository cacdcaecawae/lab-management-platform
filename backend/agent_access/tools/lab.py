"""The everyday part of the other modules. Research records are the member's own here, for advisors too: what a student
wrote reaches an advisor's AI provider only if the advisor opens it on the page and passes it on."""
from datetime import datetime, time, timedelta

from django.utils import timezone
from rest_framework import serializers

from core import modules
from core.permissions import is_advisor

from .. import files
from ..registry import Refused, paged, pick, tool
from .reports import saturday

RESEARCH = {"experiments", "runs", "datasets", "files"}
RESEARCH_PAGES = ("/experiments", "/runs", "/datasets")
LONG = 8000
PAGE = serializers.IntegerField(required=False, min_value=1, help_text="从 1 开始")


def search_field(text, required=False):
    return serializers.CharField(required=required, max_length=100, help_text=text)


def one(text):
    return serializers.IntegerField(min_value=1, help_text=text)


# ---- workbench, search, notices

@tool("本人的待办：没做完的任务、组会行动项、近期预约、要登记的使用、借用的试件、退回或没提交的采购、本周周报交了没有。"
      "导师另有未交周报的人和待看的份数，管理员和终审人另有待审的采购。", module="workbench")
def my_todo(site):
    data = site.get("/api/dashboard/")
    my, supervisor = data["my"], data["supervisor"]
    booking = {"booking": "id", "equipment": "equipment.name"}
    result = {
        "today": str(timezone.localdate()), "weekly_report_owed": my["report_owed"],
        "tasks": [pick(r, "title", "status", "due_date", task="id", project="project.name") for r in my["tasks"]],
        "action_items": [pick(r, "content", "due_date", action_item="id", meeting="meeting.title") for r in my["action_items"]],
        "upcoming_bookings": [pick(r, "start_at", "end_at", **booking) for r in my["upcoming_bookings"]],
        "bookings_to_report": [pick(r, "start_at", "end_at", **booking) for r in my["unreported_bookings"]],
        "borrowed_specimens": [pick(r, "due_date", specimen="specimen.name") for r in my["borrowed_specimens"]],
        "draft_experiments": [pick(r, "code", "title") for r in my["draft_experiments"]],
        "draft_purchases": [pick(r, "code", "purpose") for r in my["draft_purchases"]],
        "returned_purchases": [pick(r, "code", "purpose") for r in my["returned_purchases"]],
        "counts": {k.removesuffix("_count"): v for k, v in my.items() if k.endswith("_count") and v},
    }
    if supervisor:
        result["to_review"] = {
            "purchases_count": supervisor["purchases_to_review_count"],
            "purchases": [pick(r, "code", "purpose", "total", applicant="owner.name") for r in supervisor["purchases_to_review"]],
        }
        # Managers and approvers get these lists empty because they may not know, which would read as "nobody is missing".
        if is_advisor(site.user) and "reports" in modules.for_user(site.user):
            result["to_review"] |= {
                "weekly_reports_unread": supervisor["pending_reviews_count"],
                # the latest week that is due, until Saturday the one before this week; at most 20 names
                "weekly_reports_missing": {"due": saturday(supervisor["week_start"]), "count": supervisor["missing_reports_count"],
                                           "members": [r["name"] for r in supervisor["missing_reports"]]},
            }
    return result


@tool("按名称或编号在全平台查找：项目、任务、设备、试件、耗材、组会、知识库、成果、成员，以及本人的实验记录和文件。"
      "整句当成一个词匹配，用短词。不搜文件正文。每类最多列 5 条，满 5 条时可能还有，换更具体的词。"
      "导师查自己的实验记录用 my_research_records。", args={"query": serializers.CharField(min_length=2, max_length=100)})
def search_phase(site, query):
    address = files.origin(site.request)
    return {"results": [
        {"kind": group["label"], "items": [{**pick(i, "id", "title", "subtitle"), "page": address + i["link"]} for i in group["items"]]}
        for group in site.get("/api/search/", q=query) if not (group["module"] in RESEARCH and is_advisor(site.user))
    ]}


@tool("本人收到的通知，默认只列未读。不会标为已读。", module="notifications", args={
    "all": serializers.BooleanField(required=False, help_text="连已读的一起列"), "page": PAGE,
})
def list_notifications(site, all=False, page=1):
    data = site.get("/api/notifications/", unread=None if all else 1, page=page, page_size=20)
    rows = [{**pick(r, "title", "created_at", "read_at"),
             # names a student's record
             "body": "" if is_advisor(site.user) and r["link"].startswith(RESEARCH_PAGES) else r["body"]} for r in data["results"]]
    return paged(data, page, rows)


# ---- projects and tasks

@tool("组内的项目：负责人、阶段、逾期任务数。默认列本人参加的，导师和管理员默认列全组。", module="projects", args={
    "mine": serializers.BooleanField(required=False, help_text="只列本人参加或负责的"),
    "status": serializers.ChoiceField({"active": "进行中", "closed": "已结题"}, required=False, help_text="默认 active"),
    "search": search_field("项目名称里的词"), "page": PAGE,
})
def list_projects(site, mine=None, status="active", search=None, page=1):
    mine = not site.user.is_supervisor if mine is None else mine
    data = site.get("/api/projects/", mine=1 if mine else None, status=status, search=search, page=page, page_size=20)
    return {"only_mine": mine, **paged(data, page, [
        pick(r, "name", "stage", "status", "overdue_tasks", project="id", leader="leader.name") for r in data["results"]])}


@tool("一个项目的详情：成员（带编号）、没做完的任务、里程碑和最近 5 条进展。", module="projects", args={"project": one("项目编号")})
def get_project(site, project):
    row = site.get(f"/api/projects/{project}/")
    states = [site.get(f"/api/projects/{project}/tasks/", status=status, page_size=50) for status in ("doing", "todo")]
    milestones = site.get(f"/api/projects/{project}/milestones/", page_size=50)
    return {
        **pick(row, "name", "stage", "status", "description", project="id", leader="leader.name"),
        "members": [pick(m, "name", member="id") for m in row["members"]],
        "open_tasks_count": sum(s["count"] for s in states),
        "open_tasks": [{**pick(t, "title", "status", "due_date", task="id", assignee="assignee.name", milestone="milestone.title"),
                        "description": t["description"][:LONG], "description_cut": len(t["description"]) > LONG}
                       for s in states for t in s["results"]],
        "milestones_count": milestones["count"],
        "milestones": [pick(m, "title", "due_date", "done_at") for m in milestones["results"]],
        "latest_logs": [{**pick(g, "date", author="author.name"), "content": g["content"][:1000]}
                        for g in site.get(f"/api/projects/{project}/logs/", page_size=5)["results"]],
    }


@tool("新建任务（给 project 和 title）或修改任务（给 task 和要改的项）。指派给别人时对方会收到通知。每次修改都有记录，可以改回去。",
      module="projects", write=True, args={
          "task": serializers.IntegerField(required=False, min_value=1, help_text="要修改的任务编号"),
          "project": serializers.IntegerField(required=False, min_value=1, help_text="新建时的项目编号"),
          "title": serializers.CharField(required=False, max_length=200),
          "description": serializers.CharField(required=False, max_length=5000, help_text=(
              "整段替换原来的说明。修改前先用 get_project 读原文，读不到原文或 description_cut 为 true 时不要改")),
          "status": serializers.ChoiceField({"todo": "待办", "doing": "进行中", "done": "已完成"}, required=False),
          "due_date": serializers.DateField(required=False),
          "assignee": serializers.IntegerField(required=False, min_value=1, help_text="成员编号，要是项目成员，见 get_project"),
      })
def save_task(site, task=None, project=None, assignee=None, **fields):
    if assignee:
        fields["assignee_id"] = assignee
    if bool(task) == bool(project) or project and "title" not in fields or not fields:
        raise Refused("新建要给 project 和 title，修改要给 task 和要改的项")
    row = site.patch(f"/api/tasks/{task}/", fields) if task else site.post(f"/api/projects/{project}/tasks/", fields)
    return pick(row, "title", "status", "due_date", task="id", assignee="assignee.name")


# ---- meetings

@tool("组会列表和议程，新的在前。search 搜标题、纪要、议题和汇报人。", module="meetings", args={
    "search": search_field("标题、纪要、议题或汇报人里的词"), "page": PAGE,
})
def list_meetings(site, search=None, page=1):
    data = site.get("/api/meetings/", search=search, page=page, page_size=10)
    return paged(data, page, [{
        **pick(r, "date", "time", "location", "title", meeting="id"),
        "agenda": [pick(a, "topic", presenter="presenter.name") for a in r["agenda"]],
    } for r in data["results"]])


@tool("一次组会的纪要、议程和行动项。行动项有 carried_to 的是转入了那天的组会，还没有完成。", module="meetings", args={"meeting": one("组会编号")})
def get_meeting(site, meeting):
    row = site.get(f"/api/meetings/{meeting}/")
    return {
        **pick(row, "date", "time", "location", "title", meeting="id", recorder="recorder.name"),
        "minutes": row["minutes"][:LONG], "minutes_cut": len(row["minutes"]) > LONG,
        "agenda": [pick(a, "topic", presenter="presenter.name") for a in row["agenda"]],
        "action_items": [pick(a, "content", "due_date", "done_at", action_item="id", owner="owner.name", carried_to="carried_to.date")
                         for a in row["actions"]],
        "files": [f["name"] for f in row["files"]],
    }


@tool("把本人的一个组会行动项标为完成。", module="meetings", write=True, args={"action_item": one("行动项编号，见 my_todo 或 get_meeting")})
def finish_action_item(site, action_item):
    # Ticking a finished one again would move its date.
    mine = site.get("/api/action-items/", open=1, owner=site.user.pk, page_size=100)["results"]
    if action_item not in [r["id"] for r in mine]:
        raise Refused("这不是本人未完成的行动项，可能已经完成")
    return pick(site.post(f"/api/action-items/{action_item}/done/", {"done": True}), "content", "done_at", action_item="id")


# ---- research records: the member's own

RECORDS = {"experiment": "experiments", "processing": "runs"}
KIND = serializers.ChoiceField({"experiment": "实验记录", "processing": "数据处理记录"}, help_text="experiment=实验，processing=数据处理")


@tool("本人的实验记录或数据处理记录。只列本人的，导师也一样。", module="research", args={
    "kind": KIND, "status": serializers.ChoiceField({"draft": "草稿", "submitted": "已提交"}, required=False),
    "search": search_field("标题里的词或编号"), "page": PAGE,
})
def my_research_records(site, kind, status=None, search=None, page=1):
    data = site.get(f"/api/{RECORDS[kind]}/", owner=site.user.pk, status=status, search=search, ordering="-updated_at",
                    page=page, page_size=20)
    return paged(data, page, [pick(r, "code", "title", "status", "updated_at", record="id", project="project.name")
                              for r in data["results"]])


@tool("读本人的一条实验记录或数据处理记录。", module="research", args={"kind": KIND, "record": one("my_research_records 里的 record")})
def get_my_research_record(site, kind, record):
    row = site.get(f"/api/{RECORDS[kind]}/{record}/")
    if row["owner"]["id"] != site.user.pk:
        raise Refused("只能读本人的记录，别人的请在网页上看")
    result = {**pick(row, "code", "title", "status", "submitted_at", "updated_at", record="id", project="project.name"),
              "params": row["params"]}
    if kind == "experiment":
        # The first two are free text, for what is not in the inventory.
        return {**result, **pick(row, "date", "equipment", "specimen", "steps", "anomalies", "file_count",
                                 equipment_code="equipment_item.code", equipment_name="equipment_item.name"),
                "specimens": [pick(s, "code", "name") for s in row["specimen_items"]]}
    return {**result, **pick(row, "script_repo", "script_commit", "script_path", "method", "method_version", "environment", "conclusion"),
            "experiments": [pick(e, "code", "title") for e in row["experiments"]]}


@tool("新建一条实验记录草稿，或修改本人的草稿（给 record，正文按给的内容整段替换，先读原文再改）。只存草稿，提交要在网页上点。"
      "不得编造数据，缺的内容写「待补充」。", module="research", write=True, args={
          "record": serializers.IntegerField(required=False, min_value=1, help_text="修改已有草稿时的编号"),
          "title": serializers.CharField(required=False, max_length=200),
          "date": serializers.DateField(required=False, help_text="实验日期"),
          "steps": serializers.CharField(required=False, max_length=20000, help_text="实验步骤"),
          "anomalies": serializers.CharField(required=False, max_length=20000, help_text="异常与备注"),
          "project": serializers.IntegerField(required=False, min_value=1, help_text="项目编号"),
      })
def save_experiment_draft(site, record=None, project=None, **fields):
    if project:
        fields["project_id"] = project
    if not fields or not record and not {"title", "date"} <= set(fields):
        raise Refused("新建要给 title 和 date，修改要给 record 和要改的项")
    if record:
        get_my_research_record(site, "experiment", record)
    row = site.patch(f"/api/experiments/{record}/", fields) if record else site.post("/api/experiments/", fields)
    return pick(row, "code", "title", "status", record="id")


# ---- equipment

@tool("找设备：编号、位置、状态、现在有没有人用。", module="equipment", args={
    "search": search_field("名称、编号、型号、类别或位置里的词"), "idle": serializers.BooleanField(required=False, help_text="只列现在空闲可用的"),
    "page": PAGE,
})
def find_equipment(site, search=None, idle=False, page=1):
    data = site.get("/api/equipment/", search=search, idle=1 if idle else None, status="available" if idle else None,
                    page=page, page_size=20)
    return paged(data, page, [pick(r, "code", "name", "model", "location", "status", "in_use", "calibration_due",
                                   equipment="id", custodian="custodian.name") for r in data["results"]])


@tool("一台设备在某几天的预约。没列出来的时间就是空闲。", module="equipment", args={
    "equipment": one("设备编号，来自 find_equipment 的 equipment"), "start": serializers.DateField(help_text="第一天"),
    "days": serializers.IntegerField(required=False, min_value=1, max_value=14, help_text="看几天，默认 7"),
})
def equipment_bookings(site, equipment, start, days=7):
    begin = timezone.make_aware(datetime.combine(start, time()))
    device = site.get(f"/api/equipment/{equipment}/")
    rows = site.get("/api/bookings/", **{"from": begin.isoformat(), "to": (begin + timedelta(days=days)).isoformat()}, equipment=equipment)
    return {**pick(device, "name", "code", "status"), "from": begin.isoformat(), "days": days,
            "booked": [pick(r, "start_at", "end_at", "kind", "purpose", booking="id", member="user.name") for r in rows]}


@tool("本人的设备预约，新的在前。", module="equipment", args={"page": PAGE})
def my_bookings(site, page=1):
    data = site.get("/api/bookings/all/", mine=1, page=page, page_size=20)
    return paged(data, page, [pick(r, "start_at", "end_at", "purpose", booking="id", equipment="equipment.name") for r in data["results"]])


TIME = "带时区，例如 2026-12-25T14:00:00+08:00；不带时区按北京时间"


@tool("预约设备，先到先得，不用审批，全组在日历上可见。先用 equipment_bookings 查空闲，和用户确认时间后再订。"
      "已经开始的预约不能取消。", module="equipment", write=True, args={
          "equipment": one("设备编号"), "start_at": serializers.DateTimeField(help_text=TIME),
          "end_at": serializers.DateTimeField(help_text=TIME), "purpose": serializers.CharField(required=False, max_length=200),
          "project": serializers.IntegerField(required=False, min_value=1, help_text="项目编号"),
      })
def book_equipment(site, equipment, start_at, end_at, purpose="", project=None):
    data = {"equipment_id": equipment, "start_at": start_at.isoformat(), "end_at": end_at.isoformat(), "purpose": purpose}
    row = site.post("/api/bookings/", {**data, **({"project_id": project} if project else {})})
    return pick(row, "start_at", "end_at", booking="id", equipment="equipment.name")


@tool("取消本人还没开始的预约。取消后不能恢复，只能重新预约。", module="equipment", write=True, args={"booking": one("预约编号，见 my_bookings")})
def cancel_my_booking(site, booking):
    row = site.get(f"/api/bookings/{booking}/")
    if row["user"]["id"] != site.user.pk:
        raise Refused("只能取消本人的预约")
    if datetime.fromisoformat(row["start_at"]) <= timezone.now():  # the page lets managers do it, with the times before them
        raise Refused("预约已开始，不能取消")
    return pick(site.post(f"/api/bookings/{booking}/cancel/", {}), "start_at", "cancelled_at", booking="id", equipment="equipment.name")


# ---- specimens, stock, purchases, documents, achievements

@tool("找试件：编号、材料、位置、状态，借给了谁。", module="specimens", args={
    "search": search_field("名称、编号、材料或位置里的词"), "page": PAGE,
})
def find_specimens(site, search=None, page=1):
    data = site.get("/api/specimens/", search=search, page=page, page_size=20)
    return paged(data, page, [pick(r, "code", "name", "kind", "material", "dimensions", "location", "status", specimen="id",
                                   borrowed_by="current_loan.borrower.name", due="current_loan.due_date") for r in data["results"]])


@tool("查耗材库存：剩多少、放在哪、是否低于安全库存、最近的有效期。", module="inventory", args={
    "search": search_field("名称、规格或位置里的词"), "low": serializers.BooleanField(required=False, help_text="只列低于安全库存的"),
    "page": PAGE,
})
def find_consumables(site, search=None, low=False, page=1):
    data = site.get("/api/consumables/", search=search, low=1 if low else None, page=page, page_size=20)
    return paged(data, page, [pick(r, "name", "spec", "unit", "location", "stock", "safety_stock", "low", "nearest_expiry",
                                   consumable="id") for r in data["results"]])


@tool("本人的采购申请和进度。提交、审批和登记到货要在网页上操作。", module="procurement", args={"page": PAGE})
def my_purchases(site, page=1):
    data = site.get("/api/purchases/", mine=1, page=page, page_size=20)
    return paged(data, page, [{**pick(r, "code", "purpose", "status", "total", "returned", "submitted_at", fund="fund.name"),
                               "items": [i["name"] for i in r["items"]]} for r in data["results"]])


@tool("查知识库：SDK、手册、经验、流程和模板。只搜标题、说明、标签和设备，不搜文件正文。", module="knowledge", args={
    "search": search_field("一个短词"), "page": PAGE,
})
def search_knowledge(site, search=None, page=1):
    data = site.get("/api/docs/", search=search, page=page, page_size=20)
    address = files.origin(site.request)
    return paged(data, page, [{**pick(r, "title", "category", "tags", "updated_at", author="author.name", equipment="equipment.name",
                                      file="latest.name"),
                               "description": r["description"][:300], "page": f"{address}/knowledge?doc={r['id']}"} for r in data["results"]])


@tool("查组内成果。默认只列正式的（已发表、已授权等），all_states 连在投和申请中的一起列。", module="achievements", args={
    "type": serializers.ChoiceField({"paper": "论文", "patent": "专利", "award": "获奖", "software": "软著"}, required=False),
    "year": serializers.IntegerField(required=False, min_value=1950, max_value=2100),
    "mine": serializers.BooleanField(required=False, help_text="只列本人参与的"),
    "search": search_field("标题、作者或刊物里的词"),
    "all_states": serializers.BooleanField(required=False), "page": PAGE,
})
def find_achievements(site, type=None, year=None, mine=False, search=None, all_states=False, page=1):
    data = site.get("/api/achievements/", type=type, year=year, member=site.user.pk if mine else None, search=search,
                    status="all" if all_states else "formal", page=page, page_size=20)
    return paged(data, page, [pick(r, "type", "title", "authors", "venue", "date", "status", "link") for r in data["results"]])
