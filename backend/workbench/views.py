from datetime import timedelta

from django.db.models import Count, Exists, F, Max, OuterRef, Sum, Window
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.serializers import UserBriefSerializer
from core.modules import model_key
from core.permissions import is_advisor, is_finance, is_manager, is_supervisor, scope_finance, scope_group, scope_private
from equipment.models import Booking, Equipment
from equipment.queries import awaiting_report, calibration_within
from equipment.serializers import BookingSerializer, EquipmentBriefSerializer
from inventory.models import Consumable
from inventory.queries import batch_details, batches_with_balance
from inventory.serializers import ConsumableSerializer
from meetings.models import ActionItem
from meetings.serializers import MyActionItemSerializer
from projects.models import Task
from projects.queries import board_tasks
from projects.serializers import WorkbenchTaskSerializer
from procurement.models import Attachment, PurchaseRequest, Reimbursement
from procurement.queries import awaiting_review, returned_flag
from procurement.serializers import PurchaseSerializer, ReimbursementSerializer
from reports.models import WeeklyReport
from reports.queries import current_week_start, missing_students
from reports.serializers import WeeklyReportBriefSerializer
from research.models import Experiment, ProcessingRun, RecordStatus
from research.serializers import ExperimentBriefSerializer, RunBriefSerializer
from specimens.queries import group_open_loans, overdue_loans
from specimens.serializers import SpecimenBriefSerializer

LIMIT = 20  # the workbench shows the most recent items only; full lists live on each page


def limited(queryset):
    """Same snapshot for the visible rows and the total, even for grouped stock balances."""
    rows = list(queryset.annotate(preview_total=Window(Count("*")))[:LIMIT])
    return rows, rows[0].preview_total if rows else 0


def loan_preview(loan, today, include_borrower=False):
    item = {
        "loan_id": loan.pk,
        "specimen": SpecimenBriefSerializer(loan.specimen).data,
        "borrowed_at": loan.borrowed_at,
        "due_date": loan.due_date,
        "overdue": loan.due_date is not None and loan.due_date < today,
    }
    if include_borrower:
        item["borrower"] = UserBriefSerializer(loan.borrower).data
    return item


class DashboardView(APIView):
    def get(self, request):
        def visible(queryset, key=None):
            return queryset if (key or model_key(queryset.model)) in request.modules else queryset.none()

        def preview(name, queryset, serializer):
            key = "reports" if name == "missing_reports" else None
            rows, total = limited(visible(queryset, key))
            return {name: serializer(rows, many=True).data, f"{name}_count": total}

        user = request.user
        now = timezone.now()
        today = timezone.localdate(now)
        open_in_group = visible(group_open_loans(user))
        borrowed = open_in_group.filter(borrower=user).select_related("specimen").order_by(F("due_date").asc(nulls_last=True), "id")
        week_start = current_week_start()
        mine = visible(WeeklyReport.objects.filter(owner=user)).select_related("owner")
        current = mine.filter(week_start=week_start).first()
        # scoped like the bookings page: after a move to another group the old group's devices and projects stay out of sight
        bookings = scope_group(
            Booking.objects.filter(user=user, cancelled_at__isnull=True), user, "equipment__group"
        ).select_related("equipment", "user", "project", "report")
        purchases = (
            scope_finance(PurchaseRequest.objects.select_related("owner", "fund"), user)
            .prefetch_related("items")
            .annotate(returned=returned_flag())
        )
        borrowed, borrowed_count = limited(borrowed)
        data = {
            "my": {
                "borrowed_specimens": [loan_preview(loan, today) for loan in borrowed],
                "borrowed_specimens_count": borrowed_count,
                **preview(
                    "tasks",
                    board_tasks(scope_group(Task.objects.filter(assignee=user), user, "project__group_id"))
                    .filter(assignee_current=True).exclude(status=Task.Status.DONE).select_related("project"),
                    WorkbenchTaskSerializer,
                ),
                **preview(
                    "reports_needing_revision",
                    mine.filter(status=WeeklyReport.Status.NEEDS_REVISION),
                    WeeklyReportBriefSerializer,
                ),
                **preview(
                    "draft_experiments",
                    Experiment.objects.filter(owner=user, status=RecordStatus.DRAFT).order_by("-updated_at"),
                    ExperimentBriefSerializer,
                ),
                **preview(
                    "draft_runs",
                    ProcessingRun.objects.filter(owner=user, status=RecordStatus.DRAFT).order_by("-updated_at"),
                    RunBriefSerializer,
                ),
                # never-submitted drafts; a returned one is listed as 采购被退回
                **preview(
                    "draft_purchases",
                    purchases.filter(owner=user, status=PurchaseRequest.Status.DRAFT, returned=False).order_by("-updated_at"),
                    PurchaseSerializer,
                ),
                # still with me (待提交) and nothing to hand in yet: finance needs the invoice
                **preview(
                    "reimbursements_without_invoice",
                    scope_group(Reimbursement.objects.filter(owner=user, status=Reimbursement.Status.PENDING), user, "fund__group")
                    .exclude(Exists(Attachment.objects.filter(reimbursement=OuterRef("pk"), kind=Attachment.Kind.INVOICE)))
                    .select_related("owner", "fund", "purchase__owner").prefetch_related("attachments__uploaded_by")
                    .order_by("occurred_on", "id"),
                    ReimbursementSerializer,
                ),
                "current_week_report": WeeklyReportBriefSerializer(current).data if current else None,
                # current and future bookings, soonest first
                **preview("upcoming_bookings", bookings.filter(end_at__gt=now).order_by("start_at"), BookingSerializer),
                # use bookings that ended lately and still need a usage report (the bookings list's 待登记 too)
                **preview(
                    "unreported_bookings",
                    awaiting_report(bookings, now).order_by("-start_at"),
                    BookingSerializer,
                ),
                **preview(
                    "returned_purchases",
                    purchases.filter(owner=user, returned=True).order_by("-updated_at"),
                    PurchaseSerializer,
                ),
                # open action items from group meetings, the most urgent first (no due date last)
                **preview(
                    "action_items",
                    ActionItem.objects.filter(owner=user, done_at__isnull=True, meeting__group_id=user.group_id)
                    .select_related("owner", "meeting")
                    .order_by(F("due_date").asc(nulls_last=True), "id"),
                    MyActionItemSerializer,
                ),
            },
            "supervisor": None,
            "manager": None,
        }
        if is_advisor(user) or is_finance(user):
            advising = is_advisor(user)  # weekly reports are research records: the advisor's
            pending = scope_private(WeeklyReport.objects.filter(status=WeeklyReport.Status.SUBMITTED), user)
            data["supervisor"] = {
                "week_start": week_start,
                **preview(
                    "missing_reports",
                    missing_students(user, week_start) if advising else User.objects.none(),
                    UserBriefSerializer,
                ),
                **preview(
                    "pending_reviews",
                    pending.select_related("owner").order_by("submitted_at") if advising else pending.none(),
                    WeeklyReportBriefSerializer,
                ),
                # managers: waiting for the initial review; approvers: for the final review
                **preview(
                    "purchases_to_review",
                    awaiting_review(purchases, user).order_by("submitted_at"),
                    PurchaseSerializer,
                ),
            }
        if is_supervisor(user):
            # the group's projects, open tasks past their due date (the board shows them in words)
            data["overdue_tasks"] = scope_group(visible(Task.objects.all()), user, "project__group_id").filter(
                due_date__lt=today
            ).exclude(status=Task.Status.DONE).count()
        if is_manager(user):
            to_check = scope_group(Equipment.objects.filter(status=Equipment.Status.NEEDS_CHECK), user)
            low_stock = (
                scope_group(Consumable.objects.all(), user)
                .annotate(stock=Sum("txns__quantity", default=0), stock_version=Max("txns__id", default=0))
                .filter(stock__lt=F("safety_stock"))
                .order_by("name", "spec", "id")
                .prefetch_related(batch_details())
            )
            overdue = overdue_loans(open_in_group, today=today).select_related("specimen", "borrower").order_by("due_date", "id")
            calibration = calibration_within(scope_group(Equipment.objects.all(), user), today=today).order_by("calibration_due", "id")
            expiring_batches = batches_with_balance().filter(
                consumable__group_id=user.group_id, consumable__tracks_batches=True, stock__gt=0,
                expires_on__lte=today + timedelta(days=30),
            ).annotate(item_name=F("consumable__name")).order_by("expires_on", "id")
            overdue, overdue_count = limited(overdue)
            calibration, calibration_count = limited(visible(calibration))
            expiring_batches, expiring_count = limited(visible(expiring_batches))
            group_purchases = purchases.filter(owner__group_id=user.group_id)
            data["manager"] = {
                **preview(
                    "pending_signups",
                    scope_group(User.objects.filter(pending=True), user).order_by("date_joined"),
                    UserBriefSerializer,
                ),
                # approved, not bought yet; bought, not arrived yet
                **preview(
                    "to_purchase",
                    group_purchases.filter(status=PurchaseRequest.Status.APPROVED).order_by("updated_at"),
                    PurchaseSerializer,
                ),
                **preview(
                    "to_receive",
                    group_purchases.filter(status=PurchaseRequest.Status.PURCHASED).order_by("updated_at"),
                    PurchaseSerializer,
                ),
                "overdue_loans": [loan_preview(loan, today, include_borrower=True) for loan in overdue],
                "overdue_loans_count": overdue_count,
                "calibration_due": [
                    {**EquipmentBriefSerializer(device).data, "calibration_due": device.calibration_due}
                    for device in calibration
                ],
                "calibration_due_count": calibration_count,
                "expiring_batches": [
                    {"id": b.id, "batch_no": b.batch_no, "expires_on": b.expires_on, "stock": b.stock,
                     "consumable__name": b.item_name}
                    for b in expiring_batches
                ],
                "expiring_batches_count": expiring_count,
                **preview("equipment_to_check", to_check.order_by("code"), EquipmentBriefSerializer),
                **preview("low_stock", low_stock, ConsumableSerializer),
            }
        return Response(data)
