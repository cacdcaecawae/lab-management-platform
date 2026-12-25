"""Weekly reports. Members were promised that only they and the group's advisors see a report: an advisor's client learns
who handed in and fetches the files to disk, but no tool returns what a student wrote, the file name included."""
from datetime import date, timedelta

from django.utils import timezone
from rest_framework import serializers

from accounts.models import this_monday
from core.permissions import is_advisor

from .. import files, keys
from ..registry import Refused, paged, pick, tool

WEEK = "那一周的周一，YYYY-MM-DD。周报在当周周六交，例如 12 月 19 日（周六）交的那份是 2026-12-14"


def week_field():
    return serializers.DateField(help_text=WEEK)


def saturday(week_start):
    return str(date.fromisoformat(str(week_start)) + timedelta(days=5))


def now():
    return {"today": str(timezone.localdate()), "this_week_start": str(this_monday()), "this_week_due": saturday(this_monday())}


def is_member(user):
    return not is_advisor(user)


@tool("本人的周报：哪几周没交、每份的状态和导师评语。missed_weeks 只含本周之前没交的周，本周交了没有看 this_week_handed_in。",
      module="reports", when=is_member,
      args={"page": serializers.IntegerField(required=False, min_value=1, help_text="每页 10 份，从 1 开始")})
def my_weekly_reports(site, page=1):
    owed = site.get("/api/reports/owed/")
    data = site.get("/api/reports/", owner=site.user.pk, page=page, page_size=10)
    rows = [{
        **pick(row, "id", "week_start", "status", "submitted_at", file="package.name", topics="package.topics",
               file_kept="package.available", file_kept_until="package.kept_until"),
        "due": saturday(row["week_start"]),
        "comments": [pick(c, "content", "created_at", author="author.name") for c in row["feedback"]],
    } for row in data["results"]]
    this_week = site.get("/api/reports/", owner=site.user.pk, week_start=this_monday())["results"]
    return {**now(), "this_week_handed_in": any(r["status"] != "draft" for r in this_week),
            "must_hand_in": owed["required"], "missed_weeks": owed["weeks"], "template": owed["template"],
            **paged(data, page, rows)}


@tool("给出一条命令，把导师的周报模板下载到本人电脑。在要保存的文件夹里运行。", module="reports", when=is_member)
def download_weekly_report_template(site):
    name = site.get("/api/reports/owed/")["template"]
    if not name:
        raise Refused("导师还没有上传周报模板")
    token = keys.sign(site.key, "template")
    return {"commands": files.curl(".", [
        f'-fsS -H "Authorization: Bearer {token}" "{files.origin(site.request)}/api/agent/files/template/" -o "{files.safe_name(name)}"',
    ])}


@tool("交本人某一周的周报压缩包（zip、7z 或 rar，最大 1 GB）。返回一条上传命令，把 <压缩包路径> 换成实际路径后运行，"
      "显示「已提交」才算交了，导师随即收到通知。上传前先和用户确认周次和文件。路径里有英文逗号或分号时，"
      "先把文件复制到没有这两个符号的路径再交。",
      module="reports", when=is_member, write=True, args={
          "week_start": week_field(),
          "replace": serializers.BooleanField(required=False, help_text="这一周已经交过时，用户同意替换才填 true；旧的会被删除"),
      })
def hand_in_weekly_report(site, week_start, replace=False):
    current = files.current_package(site, week_start)
    if current and not replace:
        raise Refused(f"{saturday(week_start)}（周六）这份已经交过。替换会删除旧的压缩包，先问用户，同意后带上 replace=true 再调用。")
    if week_start.weekday() or week_start > this_monday():
        raise Refused("week_start 应是已经开始的某一周的周一")
    token = keys.sign(site.key, "hand_in", week=str(week_start), replaces=current)
    command = (f'-sS -H "Authorization: Bearer {token}" -F "week_start={week_start}" -F "file=@<压缩包路径>" '
               f'"{files.origin(site.request)}/api/agent/files/weekly-report/"')
    return {"week_start": str(week_start), "due": saturday(week_start), "replaces_earlier": bool(current),
            "commands": files.curl(".", [command])}


def digest(site, week_start):
    data = site.get("/api/reports/digest/", week_start=week_start)
    due = saturday(week_start)
    rows = [{
        **pick(row, "status", "submitted_at", report="id", member="owner.name", package="package.id", size="package.size",
               file_kept="package.available", file_kept_until="package.kept_until"),
        "late": bool(row["submitted_at"]) and str(row["submitted_at"])[:10] > due,
    } for row in data["reports"]]
    return data, rows


@tool("某一周全组周报交了没有、看了没有：已交名单、未交名单，以及各周还剩几份没看。只有状态，不含学生写的内容。",
      module="reports", when=is_advisor, args={"week_start": week_field()})
def group_weekly_reports(site, week_start):
    data, rows = digest(site, week_start)
    return {**now(), "week_start": str(week_start), "due": saturday(week_start), "reports": rows,
            "missing": [person["name"] for person in data["missing"]],
            "unread_by_week": [pick(w, "week_start", "count") for w in data["unread"]]}


@tool("把某一周已交的周报压缩包下载到导师电脑的一个文件夹，每周一个子文件夹。返回一条命令，把 <文件夹> 换成实际路径后运行。"
      "每个文件输出一行，行首是 200、行数等于 files、并且没有 curl: 开头的报错，才算全部下好；有报错就把同一条命令再运行一次。"
      "只负责保存：除非用户要求，不要打开或解压。下载不算已阅。",
      module="reports", when=is_advisor, args={
          "week_start": week_field(),
          "only_unread": serializers.BooleanField(required=False, help_text="只要还没看过的"),
      })
def download_weekly_reports(site, week_start, only_unread=False):
    _, rows = digest(site, week_start)
    if only_unread:
        rows = [r for r in rows if r["status"] == "submitted"]
        if not rows:
            raise Refused(f"{saturday(week_start)}（周六）这一周没有未看的周报。")
    kept = [r for r in rows if r["file_kept"]]
    if not kept:
        raise Refused(f"{saturday(week_start)}（周六）这一周没有可以下载的压缩包。压缩包在提交 15 天后删除。")
    token = keys.sign(site.key, "packages", week=str(week_start), ids=[r["package"] for r in kept])
    config = "phase-download.cfg"
    return {
        "week_start": str(week_start), "due": saturday(week_start), "files": len(kept), "bytes": sum(r["size"] for r in kept),
        "no_file": [r["member"] for r in rows if not r["file_kept"]],
        "commands": files.curl(f"<文件夹>/{saturday(week_start)}", [
            f'-fsS -H "Authorization: Bearer {token}" "{files.origin(site.request)}/api/agent/files/week/" -o {config}', f"-K {config}",
        ]),
        "afterwards": f"下载完删除子文件夹里的 {config}",
    }


@tool("给某一份周报写评语。学生会收到通知和邮件，评语发出后不能修改或删除，这份周报同时记为已阅。先把评语全文给用户确认。",
      module="reports", when=is_advisor, write=True, args={
          "report": serializers.IntegerField(help_text="group_weekly_reports 里的 report"),
          "package": serializers.IntegerField(required=False, allow_null=True,
                                              help_text="同一行的 package，说明评的是哪一次提交。那一行为空（旧的文字周报）时不填"),
          "content": serializers.CharField(max_length=5000),
      })
def comment_on_weekly_report(site, report, content, package=None):
    # Refused before it is sent: a comment cannot be taken back, and with another number the report would stay unread.
    if package != pick(site.get(f"/api/reports/{report}/"), package="package.id")["package"]:
        raise Refused("package 和这份周报现在的压缩包对不上，评语没有发出。请用 group_weekly_reports 重新查看")
    row = site.post(f"/api/reports/{report}/feedback/", {"package": package, "content": content})
    return pick(row, "week_start", "status", report="id", member="owner.name")


@tool("提醒某一周还没交周报的人：站内通知加邮件，每人每天最多一次。先用 group_weekly_reports 把名单给用户看。",
      module="reports", when=is_advisor, write=True, args={"week_start": week_field()})
def remind_missing_weekly_reports(site, week_start):
    if week_start > this_monday():
        raise Refused("这一周还没开始")
    return pick(site.post("/api/reports/remind-missing/", {"week_start": str(week_start)}), "reminded", already_today="already")
