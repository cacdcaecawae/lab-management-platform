from django.utils import timezone
from rest_framework import serializers

from accounts.models import User, this_monday
from accounts.serializers import UserBriefSerializer
from datasets.serializers import DatasetBriefSerializer, PageOfRecords
from datasets.versions import add_pinned_versions, pinned_ids
from research.serializers import ExperimentBriefSerializer, RunBriefSerializer

from .models import ReportFeedback, ReportFile, ReportPackage, WeeklyReport
from .packages import KEEP


class WeeklyReportBriefSerializer(serializers.ModelSerializer):
    """Embedded in the workbench."""

    owner = UserBriefSerializer(read_only=True)

    class Meta:
        model = WeeklyReport
        fields = ["id", "owner", "week_start", "status", "submitted_at"]


def validate_monday(value):
    if value.weekday() != 0:
        raise serializers.ValidationError("必须是周一的日期。")


def validate_begun(value):
    if value > this_monday():
        raise serializers.ValidationError("这一周还没开始。")


class FeedbackSerializer(serializers.ModelSerializer):
    author = UserBriefSerializer(read_only=True)
    content = serializers.CharField()

    class Meta:
        model = ReportFeedback
        fields = ["id", "author", "content", "created_at"]


class ReportFileSerializer(serializers.ModelSerializer):
    uploaded_by = UserBriefSerializer(read_only=True)
    url = serializers.SerializerMethodField()

    class Meta:
        model = ReportFile
        fields = ["id", "name", "size", "uploaded_by", "url", "created_at"]

    def get_url(self, report_file):
        return f"/api/report-files/{report_file.id}/file/"


class ReportPackageSerializer(serializers.ModelSerializer):
    kept_until = serializers.SerializerMethodField()
    available = serializers.SerializerMethodField()
    ppt = serializers.SerializerMethodField()

    class Meta:
        model = ReportPackage
        fields = ["id", "name", "size", "uploaded_at", "kept_until", "available", "direction", "number", "notes",
                  "ppt", "preview", "pages", "topics"]

    def get_kept_until(self, package):
        return (timezone.localtime(package.uploaded_at) + KEEP).date()

    def get_available(self, package):
        return bool(package.file)

    def get_ppt(self, package):
        """Its name once it can be downloaded by itself."""
        return package.ppt.rsplit("/", 1)[-1] if package.deck else ""


class OpenedPackageSerializer(ReportPackageSerializer):
    class Meta(ReportPackageSerializer.Meta):
        fields = [*ReportPackageSerializer.Meta.fields, "files"]


class WeeklyReportSerializer(serializers.ModelSerializer):
    owner = UserBriefSerializer(read_only=True)
    package = ReportPackageSerializer(read_only=True, allow_null=True)
    feedback = FeedbackSerializer(many=True, read_only=True)
    # from before packages
    experiments = ExperimentBriefSerializer(many=True, read_only=True)
    datasets = DatasetBriefSerializer(many=True, read_only=True)
    runs = RunBriefSerializer(many=True, read_only=True)
    files = ReportFileSerializer(many=True, read_only=True)

    class Meta:
        model = WeeklyReport
        fields = [
            "id", "owner", "week_start", "status", "submitted_at", "package", "feedback", "goals", "done", "findings",
            "next_plan", "experiments", "datasets", "runs", "files", "created_at", "updated_at",
        ]
        list_serializer_class = PageOfRecords

    def datasets_shown(self, report):
        return pinned_ids(report)  # for PageOfRecords

    def to_representation(self, report):
        return add_pinned_versions(super().to_representation(report), report, ["datasets"], self.context)


class OpenedReportSerializer(WeeklyReportSerializer):
    """One report, with the list of the files in its package."""

    package = OpenedPackageSerializer(read_only=True, allow_null=True)


class ReporterSerializer(UserBriefSerializer):
    required = serializers.SerializerMethodField()

    class Meta(UserBriefSerializer.Meta):
        fields = ["id", "name", "role", "identity", "required"]

    def get_required(self, member):
        return member.reports_since is not None


class ReporterChangeSerializer(serializers.Serializer):
    id = serializers.PrimaryKeyRelatedField(queryset=User.objects.none(), source="member")
    required = serializers.BooleanField()

    def get_fields(self):
        fields = super().get_fields()
        fields["id"].queryset = self.context["members"]
        return fields


class ReportQuerySerializer(serializers.Serializer):
    """Query-string params; parsed here so bad values are a 400, not a 500."""

    owner = serializers.IntegerField(required=False)
    week_start = serializers.DateField(required=False, validators=[validate_monday])
    status = serializers.ChoiceField(WeeklyReport.Status.choices, required=False)


class HandInSerializer(serializers.Serializer):
    week_start = serializers.DateField(validators=[validate_monday, validate_begun])
