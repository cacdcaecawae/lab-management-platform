"""Weekly report queries shared by the report pages, the workbench and the daily reminders."""

from datetime import timedelta

from django.utils import timezone

from accounts.models import User, this_monday
from core.permissions import scope_group

from .models import WeeklyReport

Status = WeeklyReport.Status
HANDED_IN = (Status.SUBMITTED, Status.REVIEWED)


def current_week_start():
    return this_monday()


def due_week_start():
    """The latest week whose report is due: a report is due on Saturday, so the week turns over then."""
    day = timezone.localdate() - timedelta(days=5)
    return day - timedelta(days=day.weekday())


def saturday(week_start):
    return week_start + timedelta(days=5)


def day_label(date):
    return f"{date.month}月{date.day}日"


def owing(week_start):
    """Active members who owe that week's report and have not handed it in."""
    handed_in = WeeklyReport.objects.filter(week_start=week_start, status__in=HANDED_IN).values("owner_id")
    return User.objects.filter(is_active=True, reports_since__lte=week_start).exclude(pk__in=handed_in)


def missing_students(user, week_start):
    """Those of the user's group."""
    return scope_group(owing(week_start), user).order_by("username")


def missed_weeks(member):
    """The past weeks without a report, the latest first."""
    if not member.reports_since:
        return []
    handed_in = set(WeeklyReport.objects.filter(owner=member, status__in=HANDED_IN).values_list("week_start", flat=True))
    weeks = (this_monday() - timedelta(days=7)) - member.reports_since
    found = (this_monday() - timedelta(days=7 * n) for n in range(1, weeks.days // 7 + 2))
    return [week for week in found if week not in handed_in]
