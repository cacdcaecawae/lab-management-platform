"""A year of days, today's hours and a month's models over a small ledger that answers like Magpie."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace

import pytest

from codex_access import activity, dashboard, ledger, magpie
from codex_access.models import CodexGrant
from core.models import ModuleSettings

from .test_access import BASE, gateway, save_quota
from .test_shared import BUDGET, site

URL = BASE + "activity/"
GROUP = BASE + "dashboard/"
ZONE = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 23, 14, 30, tzinfo=ZONE)  # a Wednesday
TODAY = NOW.date()
FIRST = date(2025, 12, 22)  # the Monday 52 weeks before this one


class Book:
    """Magpie's own rules: an hour for a single day, a day up to 60 of them, 24 callers in a series, all in the totals."""

    def __init__(self):
        self.calls, self.asked, self.change = [], [], lambda params, data: data

    def add(self, caller, day, hour=9, tokens=100, cost=.5, model="test/model", minute=0):
        self.calls.append((caller, datetime.combine(day, time(hour, minute), ZONE), model, tokens, cost))

    @staticmethod
    def shares(rows, key):
        found = {}
        for row in rows:
            part = found.setdefault(row[key], Counter())
            part.update(calls=1, tokens=row[3], cost=row[4], unpriced=int(not row[4]))
        return found

    def read(self, path, params, timeout):
        assert path == "usage/requests" and params["via"] == "through" and params["limit"] == 1 and 0 < timeout <= 4
        self.asked.append(params)
        period = params["period"]
        first, last = (TODAY, TODAY) if period == "today" else map(date.fromisoformat, period.split(".."))
        count = (last - first).days + 1
        assert 1 <= count <= 60
        rows = [c for c in self.calls if first <= c[1].date() <= last]
        own = [c for c in rows if params.get("callerKey") in (None, c[0])]
        begin = datetime.combine(first, time(), ZONE)
        step = timedelta(hours=1) if count == 1 else timedelta(days=1)
        kept = sorted(self.shares(own, 0).items(), key=lambda item: -item[1]["tokens"])[:24]
        series = [{"time": (begin + i * step).isoformat(), "by": {"callerKey": {}}} for i in range(24 if count == 1 else count)]
        for i, point in enumerate(series):
            part = self.shares([c for c in own if (c[1] - begin) // step == i], 0)
            point["by"]["callerKey"] = {c: {k: part[c][k] for k in ("calls", "tokens", "cost")} for c, _ in kept if c in part}

        def totals(rows, key):
            return [{"id": name, "name": "private", "calls": v["calls"], "input": v["tokens"], "output": 0, "cache_read": 0,
                     "cache_write": 0, "cost": v["cost"], "unpriced": v["unpriced"]}
                    for name, v in self.shares(rows, key).items()]
        return self.change(params, {"period": period, "series": series, "rows": [{"err": "private"}],
                                    "by": {"callerKey": totals(rows, 0), "modelAt": totals(own, 2)}})


@pytest.fixture
def book(site, gateway, monkeypatch):
    book = Book()
    monkeypatch.setattr(ledger, "read", book.read)
    monkeypatch.setattr(activity, "timezone", SimpleNamespace(now=lambda: NOW, localtime=lambda: NOW))
    monkeypatch.setattr(dashboard, "allowance", lambda snapshot, models: [])
    dashboard.cache.clear()
    activity.past.clear()
    return book


def enable(client, *members):
    for member in members:
        assert save_quota(client, member, BUDGET).data["synced"]
    return [CodexGrant.objects.get(member=m).caller for m in members]


def test_own_year_in_pieces_without_anyone_else(api, book, manager, student_a):
    caller, = enable(api(manager), student_a)
    book.add(caller, FIRST - timedelta(days=1), tokens=7)  # older than the squares
    book.add(caller, FIRST, hour=0, tokens=10)
    book.add(caller, FIRST + timedelta(days=55), hour=23, minute=59, tokens=20)
    book.add(caller, FIRST + timedelta(days=56), hour=0, tokens=30, model="test/old")
    book.add(caller, TODAY - timedelta(days=30), tokens=40, model="test/old")
    book.add(caller, TODAY - timedelta(days=29), tokens=50, cost=.25)
    book.add(caller, TODAY, hour=14, tokens=60, model="test/new")
    book.add(caller, TODAY, hour=9, tokens=70, cost=0)
    book.add("foreign", TODAY, tokens=9999, model="other/private")
    response = api(student_a).get(URL, secure=True)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    assert response.json()["to"] == "2026-12-23"
    assert {d["date"]: d["tokens"] for d in response.json()["days"]} == {
        "2025-12-22": 10, "2026-02-15": 20, "2026-02-16": 30, "2026-11-23": 40, "2026-11-24": 50, "2026-12-23": 130}
    hours = response.json()["hours"]
    assert len(hours) == 15 and {i: h["tokens"] for i, h in enumerate(hours) if h["tokens"]} == {9: 70, 14: 60}
    assert {m["model"]: (m["tokens"], m["cost"]) for m in response.json()["models"]} == {
        "test/model": (120, .25), "test/new": (60, .5)}
    assert response.json()["unpriced"] == 1
    for secret in (b"foreign", b"private", b"9999", caller.encode()):
        assert secret not in response.content
    assert {p["callerKey"] for p in book.asked} == {caller}
    # Today by the hour, seven pieces without a gap or an overlap, and the month's models.
    today, *pieces, month = [p["period"] for p in book.asked]
    assert (today, month) == ("today", "2026-11-24..2026-12-23") and len(pieces) == 7
    spans = [[date.fromisoformat(d) for d in p.split("..")] for p in pieces]
    assert spans[0][0] == FIRST and spans[-1][1] == TODAY
    assert all(b[0] - a[1] == timedelta(days=1) for a, b in zip(spans, spans[1:]))
    # The six finished pieces are kept. What can still change is read again.
    book.asked.clear()
    book.add(caller, TODAY, tokens=1)
    again = api(student_a).get(URL, secure=True).json()
    assert [p["period"] for p in book.asked] == ["today", pieces[-1], month]
    assert again["days"][:-1] == response.json()["days"][:-1] and again["days"][-1]["tokens"] == 131


def test_nothing_is_read_before_the_first_use(api, book, student_a, manager, other_advisor, ops):
    data = api(student_a).get(URL, secure=True).json()
    assert data["days"] == data["models"] == [] and data["unpriced"] == 0 and data["to"] == "2026-12-23"
    assert [h["tokens"] for h in data["hours"]] == [0] * 15
    assert api(student_a).get(URL, {"member": manager.pk}, secure=True).status_code == 404
    assert api(student_a).get(URL).status_code == 403  # plain HTTP
    assert api(other_advisor).get(URL, secure=True).status_code == 404
    assert api(ops).get(URL, secure=True).status_code == 403
    assert not book.asked and not CodexGrant.objects.exists()
    enable(api(manager), student_a)
    assert api(student_a).get(URL, secure=True).json() == data and book.asked
    assert save_quota(api(manager), student_a, None).status_code == 200
    assert api(student_a).get(URL, secure=True).status_code == 404
    ModuleSettings.objects.filter(pk=1).update(enabled=[])
    assert api(student_a).get(URL, secure=True).status_code == 404


def shifted(data):
    for point in data["series"]:
        point["time"] = (datetime.fromisoformat(point["time"]) + timedelta(days=1)).isoformat()


@pytest.mark.parametrize("only, spoil", [
    ("today", lambda d: d["series"].pop()),
    ("..", lambda d: d["series"].pop()),
    ("..", shifted),
    ("..", lambda d: d.update(period="30d")),
    ("..", lambda d: d["by"].pop("callerKey")),
    ("today", lambda d: d["by"]["callerKey"].clear()),
    ("..", lambda d: d["by"]["callerKey"].clear()),
    ("today", lambda d: d["series"][9].update(time="2026-12-23T09:30:00+08:00")),
    ("today", lambda d: d["series"][-1].update(time="2026-12-24T00:00:00+08:00")),
    ("today", lambda d: [p["by"]["callerKey"].clear() for p in d["series"]]),
    ("..", lambda d: [p["by"]["callerKey"].clear() for p in d["series"]]),
])
def test_a_year_that_does_not_add_up_is_refused(api, book, manager, student_a, only, spoil):
    caller, = enable(api(manager), student_a)
    book.add(caller, TODAY)

    def change(params, data):
        if only in params["period"]:
            spoil(data)
        return data
    client = api(student_a)
    assert client.get(URL, secure=True).status_code == 200
    activity.past.clear()
    book.change = change
    response = client.get(URL, secure=True)
    assert response.status_code == 503 and b"private" not in response.content
    book.change = lambda params, data: data
    assert client.get(URL, secure=True).status_code == 200  # nothing wrong was kept


def test_missing_total_does_not_make_an_active_member_idle(api, book, manager, student_a, student_b):
    admin = api(manager)
    one, two = enable(admin, student_a, student_b)
    book.add(one, FIRST)
    book.add(two, FIRST)

    def change(params, data):
        totals = data["by"]["callerKey"]
        data["by"]["callerKey"] = [part for part in totals if part["id"] != one]
        return data

    book.change = change
    data = admin.get(GROUP, secure=True).json()
    members = {m["id"]: m for m in data["members"]}
    assert data["incomplete"] and student_a.pk not in members
    assert members[student_b.pk]["days"] and not members[manager.pk]["days"]
    book.change = lambda params, data: data
    dashboard.cache.clear()
    data = admin.get(GROUP, secure=True).json()
    assert not data["incomplete"] and next(m for m in data["members"] if m["id"] == student_a.pk)["days"]


def lost(data):
    raise magpie.Unavailable()


@pytest.mark.parametrize("spoil", [
    lost,
    lambda d: d["by"].pop("modelAt"),
    lambda d: d["by"]["modelAt"][0].pop("input"),
    lambda d: d["by"]["modelAt"][0].update(input=1),
    lambda d: d["by"]["modelAt"][0].update(cost=9),
])
def test_a_model_split_that_fails_costs_only_the_split(api, book, manager, student_a, student_b, spoil):
    one, two = enable(api(manager), student_a, student_b)
    for caller in (one, two):
        book.add(caller, TODAY, tokens=5)

    def change(params, data):
        if params["period"].startswith("2026-11-24") and params["callerKey"] == one:
            spoil(data)
        return data
    book.change = change
    own = api(student_a).get(URL, secure=True)
    assert own.status_code == 200 and own.json()["models"] is None and own.json()["days"][0]["tokens"] == 5
    data = api(manager).get(GROUP, secure=True).json()
    rows = {m["id"]: m for m in data["members"]}
    assert data["incomplete"] is False and rows[student_a.pk]["days"] and rows[student_a.pk]["models"] is None
    assert rows[student_b.pk]["models"] == [{"model": "test/model", "tokens": 5, "cost": .5}]


def test_a_slow_gateway_finishes_on_the_next_try_and_leaves_threads_free(book, monkeypatch):
    clock, callers = [0], [f"member-{i}" for i in range(3)]
    monkeypatch.setattr(activity, "monotonic", lambda: clock[0])
    for caller in callers:
        book.add(caller, TODAY)

    def slow(params, data):
        clock[0] += 3.5
        return data
    book.change = slow
    with pytest.raises(magpie.Unavailable):
        activity.read(callers)
    assert clock[0] <= activity.SECONDS + 4 and len(activity.past._cache) == 5
    book.asked.clear()
    _, _, used = activity.read(callers)
    assert all(row["days"] for row in used.values()) and len(book.asked) == 6  # today, two pieces, three members' models

    monkeypatch.setattr(activity, "SLOTS", SimpleNamespace(acquire=lambda timeout: False))
    book.asked.clear()
    with pytest.raises(magpie.Unavailable):
        activity.read(callers)
    assert not book.asked


def test_unknown_model_names_stay_out_and_their_use_stays_in(api, book, manager, student_a):
    caller, = enable(api(manager), student_a)
    book.add(caller, TODAY, tokens=5, model="no provider")
    book.add(caller, TODAY, tokens=6, model="<b>/x y")
    models = api(student_a).get(URL, secure=True).json()["models"]
    assert models == [{"model": "历史模型", "tokens": 11, "cost": 1}]


def test_group_beyond_the_24_of_a_series(book):
    callers = [f"member-{i}" for i in range(30)]
    for i, caller in enumerate(callers):
        for ago in (0, 100):
            book.add(caller, TODAY - timedelta(days=ago), tokens=i + 1, cost=(i + 1) / 10, model=f"test/{i % 10}")
    book.add("foreign", TODAY, tokens=10**6)
    to, idle, used = activity.read(callers)
    assert to == TODAY and set(used) == set(callers) and idle["days"] == []
    for i, caller in enumerate(callers):
        assert [d["tokens"] for d in used[caller]["days"]] == [i + 1, i + 1]
        assert used[caller]["models"] == [{"model": f"test/{i % 10}", "tokens": i + 1, "cost": (i + 1) / 10}]
        assert used[caller]["hours"][9]["tokens"] == i + 1
    assert {p.get("callerKey") for p in book.asked} == {None, *callers}

    # One member the gateway cannot tell apart is unknown, not idle. The others are unaffected.
    def change(params, data):
        if params.get("callerKey") == "member-0":
            raise magpie.Unavailable()
        return data
    book.change = change
    activity.past.clear()
    _, _, used = activity.read(callers)
    assert used["member-0"] is None and used["member-1"]["days"]
    book.change = lambda params, data: data
    assert activity.read(callers)[2]["member-0"]["days"]  # not kept as unknown either


def test_group_page_names_everyone_and_only_this_group(api, book, gateway, manager, advisor, student_a, student_b,
                                                       other_manager, ops):
    admin = api(manager)
    one, two = enable(admin, student_a, student_b)
    book.add(one, TODAY, tokens=10)
    book.add(two, TODAY - timedelta(days=200), tokens=20)
    book.add("foreign", TODAY, tokens=9999, model="other/private")
    assert api(student_a).get(GROUP, secure=True).status_code == 403
    assert api(other_manager).get(GROUP, secure=True).status_code == 404
    assert api(ops).get(GROUP, secure=True).status_code == 403
    assert admin.get(GROUP, {"callerKey": "foreign"}, secure=True).status_code == 404
    assert not book.asked
    response = api(advisor).get(GROUP, secure=True)
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    for secret in (b"foreign", b"private", b"9999", one.encode(), two.encode()):
        assert secret not in response.content
    data = response.json()
    assert data["to"] == "2026-12-23" and data["incomplete"] is False
    rows = {m["id"]: m for m in data["members"]}
    assert set(rows) == {manager.pk, advisor.pk, student_a.pk, student_b.pk}
    assert [d["tokens"] for d in rows[student_a.pk]["days"]] == [10] and rows[student_a.pk]["quota"]["period"] == "week"
    assert [d["tokens"] for d in rows[student_b.pk]["days"]] == [20] and rows[student_b.pk]["models"] == []
    assert rows[manager.pk]["days"] == [] and rows[manager.pk]["quota"]["amount"] == 10  # the default budget
    assert {len(m["hours"]) for m in data["members"]} == {15}  # the page adds them up hour by hour

    asked = len(book.asked)
    assert admin.get(GROUP, secure=True).json() == data and len(book.asked) == asked  # kept for 20 seconds
    assert save_quota(admin, student_a, None).status_code == 200
    rows = {m["id"]: m for m in admin.get(GROUP, secure=True).json()["members"]}
    assert len(book.asked) > asked and rows[student_a.pk]["quota"] is None and rows[student_a.pk]["days"]

    # A member whose use does not add up is missing with a sign, never listed as idle.
    def change(params, data):
        for point in data["series"]:
            point["by"]["callerKey"].pop(one, None)
        return data
    book.change = change
    dashboard.cache.clear()
    data = admin.get(GROUP, secure=True).json()
    assert data["incomplete"] is True and {m["id"] for m in data["members"]} == {manager.pk, advisor.pk, student_b.pk}
    book.change = lambda params, data: data

    gateway[0]["name"] = "renamed"
    dashboard.cache.clear()
    data = admin.get(GROUP, secure=True).json()
    assert data["incomplete"] is True and student_a.pk not in {m["id"] for m in data["members"]}
    book.change = lambda params, data: {}
    dashboard.cache.clear()
    data = admin.get(GROUP, secure=True).json()
    assert data["members"] is None and data["accounts"] == []
    ModuleSettings.objects.filter(pk=1).update(enabled=[])
    assert admin.get(GROUP, secure=True).status_code == 404


def test_people_who_left_stay_only_with_their_use(api, book, manager, student_a, student_b):
    caller, _ = enable(api(manager), student_a, student_b)
    book.add(caller, TODAY - timedelta(days=5))
    for person in (student_a, student_b):
        person.is_active = False
        person.save()
    data = api(manager).get(GROUP, secure=True).json()
    ids = [m["id"] for m in data["members"]]
    assert student_a.pk in ids and student_b.pk not in ids and data["incomplete"] is False
