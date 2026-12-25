from django.db import transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from accounts.models import User, this_monday
from accounts.serializers import UserBriefSerializer
from core import mail, renderer
from core.exceptions import Conflict
from core.files import checked_upload, delete_on_commit, download
from core.filters import Ordering, Search
from core.models import Notification
from core.notifications import notify
from core.permissions import IsActiveMember, IsAdvisor, IsSupervisor, is_advisor, scope_group, scope_private

from . import packages
from .models import ReportFile, ReportPackage, ReportTemplate, WeeklyReport
from .queries import day_label, due_week_start, missed_weeks, missing_students, saturday
from .serializers import (FeedbackSerializer, HandInSerializer, OpenedReportSerializer, ReporterChangeSerializer,
                          ReporterSerializer, ReportFileSerializer, ReportQuerySerializer, WeeklyReportSerializer)

Status = WeeklyReport.Status


class WeeklyReportViewSet(viewsets.ReadOnlyModelViewSet):
    """Read by the owner and the group's advisors. The owner writes by handing in a package, an advisor by reading and
    commenting."""

    filter_backends = [Search, Ordering]
    search_fields = ["owner__name", "package__name", "goals", "done", "findings", "next_plan"]
    ordering_fields = ["week_start", "submitted_at"]

    def get_serializer_class(self):
        return WeeklyReportSerializer if self.action in ("list", "digest") else OpenedReportSerializer

    def get_queryset(self):
        qs = scope_private(WeeklyReport.objects.all(), self.request.user)
        if self.action == "list":
            qs = qs.filter(**self._query(self.request.query_params))
        if self.action in ("list", "digest"):
            qs = qs.defer("package__files")
        return qs.select_related("owner", "package").prefetch_related(
            "experiments", "datasets", "runs", "feedback__author",
            Prefetch("files", ReportFile.objects.select_related("uploaded_by")),
        )

    def _query(self, values):
        query = ReportQuerySerializer(data=values)
        query.is_valid(raise_exception=True)
        return query.validated_data

    def _opened(self, report, code=status.HTTP_200_OK):
        # Read again with everything it shows: feedback may have just been added.
        return Response(self.get_serializer(self.get_queryset().get(pk=report.pk)).data, code)

    @action(detail=False, methods=["post"], parser_classes=[MultiPartParser], url_path="package")
    def hand_in(self, request):
        """The package of a week, handed in once it has arrived. The same week again replaces it: it is unread again
        and keeps the time of the first one."""
        if is_advisor(request.user):
            raise PermissionDenied("导师不用交周报。")
        query = HandInSerializer(data=request.data)
        query.is_valid(raise_exception=True)
        week_start = query.validated_data["week_start"]
        uploaded, name = checked_upload(request, max_size=packages.LIMIT)
        name = name[-255:]
        found = packages.describe(uploaded, name, request.user, week_start)
        package = ReportPackage(name=name, size=uploaded.size, **found)
        package.file.save(name, uploaded, save=False)  # written before the lock: a big file must not hold it
        now = timezone.now()
        try:
            with transaction.atomic():
                report, new = WeeklyReport.objects.select_for_update().get_or_create(
                    owner=request.user, week_start=week_start, defaults={"status": Status.SUBMITTED, "submitted_at": now})
                unread = not new and report.status == Status.SUBMITTED
                if not new:
                    report.status, report.submitted_at = Status.SUBMITTED, report.submitted_at or now
                    report.save()
                # Locked: a preview being finished right now is stored before this or finds its row gone.
                for old in ReportPackage.objects.select_for_update().filter(report=report):
                    delete_on_commit([old.file, old.deck, old.slides])
                    old.delete()
                package.report = report
                package.save()
                if not unread:
                    notify(request.user.group_id, "有新的周报", f"/reports/{report.pk}", role="advisor",
                           body=f"{request.user.display_name} · {day_label(saturday(week_start))}")
        except Exception:
            package.file.delete(save=False)
            raise
        return self._opened(report, status.HTTP_201_CREATED)

    def _reviewed(self, request, comment=None):
        """An advisor has been through a student's report, or comments on it: comment(report) with its row locked."""
        with transaction.atomic():
            report = get_object_or_404(WeeklyReport.objects.select_for_update(), pk=self.get_object().pk)
            if report.owner_id == request.user.id:
                raise PermissionDenied("不能批阅自己的周报。")
            if report.status == Status.DRAFT:
                raise Conflict("这份周报还没有提交。", code="invalid_state")
            seen = request.data.get("package") == ReportPackage.objects.filter(report=report).values_list("pk", flat=True).first()
            if comment:
                comment(report)
            elif not seen:
                raise Conflict("压缩包刚被替换，请重新打开。", code="replaced")
            # Replaced while the page was open: nobody has seen the new one.
            if seen and report.status == Status.SUBMITTED:
                report.status = Status.REVIEWED
                report.save()
        return report

    @action(detail=True, methods=["post"], permission_classes=[IsActiveMember, IsAdvisor])
    def read(self, request, pk=None):
        """The advisor saw the last slide, downloaded it or went on to the next one."""
        return self._opened(self._reviewed(request))

    @action(detail=True, methods=["post"], permission_classes=[IsActiveMember, IsAdvisor])
    def feedback(self, request, pk=None):
        serializer = FeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        def comment(report):
            serializer.save(report=report, author=request.user)
            notify(report.owner.group_id, "周报有新评语", f"/reports/{report.pk}", recipient_ids=[report.owner_id],
                   body=f"{request.user.display_name} · {day_label(saturday(report.week_start))}")

        report = self._reviewed(request, comment)
        if report.owner.is_active and report.owner.email:
            mail.send_quietly(
                "[周报] 有新评语", f"{request.user.display_name} 给你 {day_label(saturday(report.week_start))}的周报写了评语。",
                [report.owner.email], "周报评语", link=f"/reports/{report.pk}")
        return self._opened(report)

    @action(detail=False, methods=["post"], url_path="remind-missing", permission_classes=[IsActiveMember, IsAdvisor])
    def remind_missing(self, request):
        """Remind the members who have not handed in that week's report: a notification each, and one mail (Bcc) when
        mail is on. At most once a day per member and week, so a second click does not nag."""
        week_start = self._query(request.data).get("week_start", due_week_start())
        title = f"请提交 {day_label(saturday(week_start))}的周报"
        missing = list(missing_students(request.user, week_start))
        # shortcut: two advisors clicking in the same instant may both remind; keep a per-week record if that matters.
        reminded = set(
            Notification.objects.filter(recipient__in=missing, title=title, created_at__date=timezone.localdate())
            .values_list("recipient_id", flat=True)
        )
        fresh = [user for user in missing if user.pk not in reminded]
        with transaction.atomic():
            notify(request.user.group_id, title, "/reports", recipient_ids=[user.pk for user in fresh])
        emails = [user.email for user in fresh if user.email]
        body = f"{request.user.display_name} 提醒你提交 {day_label(saturday(week_start))}的周报。请登录 Phase，在“周报”里上传压缩包。"
        mail.send_quietly(f"[周报] {title}", body, emails, "周报催交", bcc=True, link="/reports")
        return Response({"reminded": len(fresh), "already": len(reminded)})

    @action(detail=False, permission_classes=[IsActiveMember, IsAdvisor])
    def digest(self, request):
        """One week of the group, and how many reports nobody has read yet in every week: a late one lands in an old one."""
        week_start = self._query(request.query_params).get("week_start", due_week_start())
        others = self.get_queryset().exclude(owner=request.user)
        reports = others.filter(week_start=week_start).exclude(status=Status.DRAFT).order_by("owner__name", "owner_id")
        unread = (scope_private(WeeklyReport.objects.filter(status=Status.SUBMITTED), request.user).exclude(owner=request.user)
                  .order_by("-week_start").values("week_start").annotate(count=Count("pk")))
        return Response({
            "week_start": week_start,
            "reports": self.get_serializer(reports, many=True).data,
            "missing": UserBriefSerializer(missing_students(request.user, week_start), many=True).data,
            "unread": list(unread),
        })

    @action(detail=False)
    def owed(self, request):
        """Whether the reader owes weekly reports, the past weeks without one, and the group's template. An advisor asks
        for a member with ?owner=."""
        member = request.user
        owner = self._query(request.query_params).get("owner")
        if owner not in (None, member.pk):
            if not is_advisor(member):
                raise NotFound()
            member = get_object_or_404(scope_group(User.objects.all(), member), pk=owner)
        template = ReportTemplate.objects.filter(group=request.user.group_id).first()
        return Response({"required": member.reports_since is not None, "weeks": missed_weeks(member),
                         "template": template.name if template else ""})

    @action(detail=False, methods=["get", "patch"], permission_classes=[IsActiveMember, IsAdvisor])
    def reporters(self, request):
        """Who owes a weekly report. A PATCH names only those who change."""
        members = scope_group(User.objects.filter(is_active=True).exclude(role=User.Role.ADVISOR), request.user)
        if request.method == "PATCH":
            changes = ReporterChangeSerializer(data=request.data, many=True, context={"members": members})
            changes.is_valid(raise_exception=True)
            for required in (True, False):
                chosen = members.filter(pk__in=[c["member"].pk for c in changes.validated_data if c["required"] == required])
                # Someone who owes them already keeps the week they started with.
                chosen.filter(reports_since__isnull=required).update(reports_since=this_monday() if required else None)
        return Response(ReporterSerializer(members.order_by("username"), many=True).data)

    @action(detail=False)
    def template(self, request):
        """The group's own form of a report, as the advisor hands it out."""
        found = get_object_or_404(ReportTemplate, group=request.user.group_id)
        return download(found.file, found.name, as_attachment=True)

    @template.mapping.post
    def set_template(self, request):
        if not IsSupervisor().has_permission(request, self):
            raise PermissionDenied(IsSupervisor.message)
        uploaded, name = checked_upload(request, max_size=packages.DECK_LIMIT)
        with transaction.atomic():
            old = ReportTemplate.objects.select_for_update().filter(group=request.user.group_id).first()
            found = old or ReportTemplate(group=request.user.group)
            if old:
                delete_on_commit([old.file])
            found.name, found.size = name[-255:], uploaded.size
            found.file.save(name, uploaded, save=False)
            found.save()
        return Response({"template": found.name})


class ReportPackageViewSet(viewsets.GenericViewSet):
    """The slides as pictures, and the files themselves while they are kept."""

    def get_queryset(self):
        return scope_private(ReportPackage.objects.defer("files"), self.request.user, owner_field="report__owner")

    @action(detail=True, url_path=r"pages/(?P<page>[0-9]{1,3})")
    def pages(self, request, pk=None, page=None):
        package = self.get_object()
        if int(page) > package.pages or not package.slides:
            raise NotFound()
        response = renderer.page_image(package.slides, int(page))
        response["Cache-Control"] = "private, max-age=600"  # another package is another address
        return response

    @action(detail=True)
    def package(self, request, pk=None):
        package = self.get_object()
        return self._file(package.file, package.name)

    @action(detail=True)
    def ppt(self, request, pk=None):
        package = self.get_object()
        return self._file(package.deck, package.ppt.rsplit("/", 1)[-1])

    def _file(self, stored, name):
        if not stored:
            raise NotFound("压缩包已删除")
        return download(stored, name)


class ReportFileViewSet(viewsets.GenericViewSet):
    """Files of the reports from before packages: download only."""

    def get_queryset(self):
        return scope_private(ReportFile.objects.all(), self.request.user, owner_field="report__owner")

    @action(detail=True)
    def file(self, request, pk=None):
        report_file = self.get_object()
        return download(report_file.file, report_file.name)
