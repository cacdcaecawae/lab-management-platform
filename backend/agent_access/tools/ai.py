"""The member's own AI use, chats and computers; for advisors and managers who used how much. Single requests, chats and
computers are the member's alone: their endpoints know no other reader, and neither do these tools."""
from datetime import date, timedelta

from django.conf import settings
from rest_framework import serializers

from core.permissions import is_supervisor

from ..registry import Refused, paged, pick, tool

EITHER = ("ai", "codex")
PART = 6000
RANGE = {
    "start": serializers.DateField(required=False, help_text="起始日期（含），近一年之内。和 end 一起给"),
    "end": serializers.DateField(required=False, help_text="结束日期（含）"),
}
PAGE = serializers.IntegerField(required=False, min_value=1, help_text="从 1 开始")


def state(row):
    """In the order of the page (frontend AIMemberKeys.vue)."""
    if not row["active"]:
        return "账号已停用"
    if row["operator_required"]:
        return "等待运维核对"
    if row["missing"]:
        return "网关里没有这个人的记录，需要管理员或导师重新保存额度"
    if row["first_use"]:
        return "首次开通没有完成"
    if row["sync_pending"]:
        return "额度正在同步"
    if not row["enabled"]:
        return "未开通或已暂停"
    return "可用" if row["revision"] else "可用，还没有用过"


def quota(row):
    found = row["quota"]
    if not found:
        return None
    left = None if found["used"] is None else round(max(0, found["amount"] - found["used"]), 4)
    return {**pick(found, "period", "amount", "used", "reset"), "left": left}


def total(days, start, end):
    chosen = [d for d in days if str(start) <= d["date"] <= str(end)]
    return {"tokens": sum(d["tokens"] for d in chosen), "cost": round(sum(d["cost"] for d in chosen), 4)}


def top(models):
    if models is None:
        return None
    ranked = sorted(models, key=lambda m: -m["tokens"])
    return [{**pick(m, "model", "tokens"), "cost": round(m["cost"], 4)} for m in ranked[:5]]


def chosen_range(start, end, to):
    if bool(start) != bool(end) or start and not to - timedelta(days=364) <= start <= end:
        raise Refused("start 和 end 要一起给，start 不晚于 end，只能查近一年")
    return (start, end) if start else (to - timedelta(days=29), to)


def daily(days, start, end):
    """Day by day only for a range short enough to read."""
    if end - start > timedelta(days=61):
        return None
    return [{**pick(d, "date", "tokens"), "cost": round(d["cost"], 4)} for d in days if str(start) <= d["date"] <= str(end)]


@tool("本人的 AI 用量：额度、剩余、重置时间，今天、近 7 天、近 30 天、近一年的 Token 和费用（美元），近 30 天用得最多的模型。"
      "给 start 和 end 时另外返回这段时间的合计和每天的数。", module=EITHER, args=RANGE)
def my_ai_usage(site, start=None, end=None):
    row = next(r for r in site.get("/api/codex/overview/")["members"] if r["id"] == site.user.pk)
    result = {"state": state(row), "quota": quota(row), "counted_since": row["reset_at"]}
    if row["usage"]:
        result["requests"] = {period: row["usage"][period]["calls"] for period in ("today", "month", "total")}
        result["cost_this_month"] = row["usage"]["month"]["cost"]
    if "suffix" in row and row["needs_refresh"]:
        result["local_key"] = "本机 Codex 的密钥需要在「本地 Codex」页重新领取"
    if not row["enabled"] or row["sync_pending"] or row["operator_required"] or row["missing"]:
        return result
    try:
        year = site.get("/api/codex/activity/")
    except Refused:
        return {**result, "note": "用量明细暂时读不到，不代表没有用过"}
    days, to = year["days"], date.fromisoformat(year["to"])
    result.update({
        "today": total(days, to, to), "last_7_days": total(days, to - timedelta(days=6), to),
        "last_30_days": total(days, to - timedelta(days=29), to), "last_year": total(days, date.min, to),
        "unpriced_requests_in_the_year": year["unpriced"], "models_last_30_days": top(year["models"]),
    })
    if start or end:
        start, end = chosen_range(start, end, to)
        result["range"] = {"start": str(start), "end": str(end), **total(days, start, end), "by_day": daily(days, start, end)}
    return result


@tool("本人逐条的 AI 调用记录，默认近 30 天，新的在前，每页 20 条。用来查哪次花得多、哪次失败、是网页还是本机发出的。"
      "没有提问和回答的内容。", module=EITHER, args={
          "day": serializers.DateField(required=False, help_text="只看这一天"),
          "model": serializers.CharField(required=False, max_length=128, help_text="完整的模型名，见返回的 models"),
          "page": PAGE,
      })
def my_ai_requests(site, day=None, model=None, page=1):
    try:
        data = site.get("/api/codex/usage/", day=day, model=model, page=page)
    except Refused as refusal:
        raise Refused(f"{refusal} 这次没有读到记录，不代表没有调用过。AI 暂停或额度正在同步时看不了，状态见 my_ai_usage") from None
    rows = [{**pick(r, "time", "model", "effort", "fast", "ok", "input", "output", "cost", duration_ms="duration"),
             "from": "网页 AI" if r["web"] else "本机"} for r in data["results"]]
    return {**pick(data, "count", "tokens", "cost", "unpriced", "models"), "page": page,
            "more": page * 20 < data["count"], "items": rows}


@tool("找本人以前的网页 AI 对话，按标题和自己提过的问题搜索，不给 search 就列最近的。"
      "闲置超过 kept_days 天的对话已经删除，找不到不代表没有问过。", module="ai", args={
    "search": serializers.CharField(required=False, max_length=100, help_text="一个或几个词，空格隔开表示都要有"), "page": PAGE,
})
def find_my_ai_chats(site, search=None, page=1):
    data = site.get("/api/ai/conversations/", search=search, page=page, page_size=20)
    return {"kept_days": settings.PHASE_AI_HISTORY_DAYS,
            **paged(data, page, [pick(r, "title", "updated_at", chat="id") for r in data["results"]])}


@tool("读本人的一次网页 AI 对话。只给 chat 时返回最近 30 轮的提纲，再用 turn 读某一轮的全文；长回答分段，按 next_offset 接着读。",
      module="ai", args={
          "chat": serializers.IntegerField(min_value=1, help_text="find_my_ai_chats 里的 chat"),
          "turn": serializers.IntegerField(required=False, min_value=1),
          "offset": serializers.IntegerField(required=False, min_value=0, help_text="回答从第几个字开始"),
      })
def read_my_ai_chat(site, chat, turn=None, offset=0):
    data = site.get(f"/api/ai/conversations/{chat}/")
    if not turn:
        return {**pick(data, "title", "updated_at"), "turns_in_all": len(data["turns"]), "turns": [
            {**pick(t, "model", "state", turn="id"), "question": t["question"][:120], "answer_length": len(t["answer"])}
            for t in data["turns"][-30:]]}
    found = next((t for t in data["turns"] if t["id"] == turn), None)
    if not found:
        raise Refused("这次对话里没有这一轮")
    answer = found["answer"]
    result = {
        **pick(found, "model", "effort", "state", "question", turn="id"), "answer": answer[offset:offset + PART],
        "next_offset": offset + PART if offset + PART < len(answer) else None,
        "files": [f["name"] for f in found["files"]],
        "sources": [pick(s, "title", "url") for s in (found["sources"] or [])[:16]],
    }
    if found["state"] != "done":
        result["note"] = "这一轮还没答完或中途断了，回答可能不完整或是空的"
    return result


@tool("本人接入远程 Codex 的电脑，以及现在是否在线。", module="handoff")
def my_computers(site):
    return {"computers": [pick(r, "online", name="label", last_seen="seen_at") for r in site.get("/api/codex/handoffs/")[:20]]}


@tool("全组的 AI 用量排名，默认近 30 天：每人的 Token、费用、最近一次使用和额度。给 member 时返回这个人的每天用量和常用模型。"
      "没有任何人的提问内容。", module=EITHER, when=is_supervisor, args={
          **RANGE, "member": serializers.IntegerField(required=False, min_value=1, help_text="成员编号"),
      })
def group_ai_usage(site, start=None, end=None, member=None):
    data = site.get("/api/codex/dashboard/")
    if data["members"] is None:
        raise Refused("用量暂时读不到，不代表没有人用过，请稍后再试")
    start, end = chosen_range(start, end, date.fromisoformat(data["to"]))
    rows = [{
        **pick(m, "name", member="id"), **total(m["days"], start, end),
        "last_used": m["days"][-1]["date"] if m["days"] else None, "quota": quota(m),
        "unpriced_requests_in_the_year": m["unpriced"],
    } for m in data["members"] if member in (None, m["id"])]
    result = {"start": str(start), "end": str(end)}
    if data["incomplete"]:
        result["note"] = "有成员的数据没有核对上，未列出，合计偏少"
    if member:
        if not rows:
            raise Refused("没有读到这个人的用量，可能是数据没有核对上，不代表没有用过" if data["incomplete"] else "没有这个人的用量")
        found = next(m for m in data["members"] if m["id"] == member)
        return {**result, **rows[0], "by_day": daily(found["days"], start, end), "models_last_30_days": top(found["models"])}
    rows.sort(key=lambda r: (-r["tokens"], r["name"]))
    return {**result, "tokens": sum(r["tokens"] for r in rows), "cost": round(sum(r["cost"] for r in rows), 4),
            "people": len(rows), "members": rows[:60]}
