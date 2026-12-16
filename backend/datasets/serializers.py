from django.db import models
from django.urls import reverse
from rest_framework import serializers

from accounts.serializers import UserBriefSerializer
from core.permissions import scope_group
from core.preview import preview_kind
from core.serializers import LinkedModelSerializer
from projects.models import Project
from projects.serializers import ProjectBriefSerializer

from .models import DataFile, Dataset
from .versions import current_version, read_now, version_read


class DatasetBriefSerializer(serializers.ModelSerializer):
    """Embedded in experiments, runs and reports; see versions.add_pinned_versions."""

    class Meta:
        model = Dataset
        fields = ["id", "code", "name", "kind"]


class PageOfRecords(serializers.ListSerializer):
    """A list page of datasets, or of records pinning dataset versions. What the viewer reads of every dataset the rows
    show is asked once for the page, before the rows ask one by one (versions.read_now), so the page costs the same
    queries however many rows. The row serializer names the datasets: datasets_shown(row)."""

    def to_representation(self, data):
        rows = list(data.all() if isinstance(data, models.Manager) else data)
        read_now(self.context, {pk for row in rows for pk in self.child.datasets_shown(row)})
        return super().to_representation(rows)


class DatasetSerializer(LinkedModelSerializer):
    linked_modules = {"project_id": "projects"}
    project = ProjectBriefSerializer(read_only=True)
    project_id = serializers.PrimaryKeyRelatedField(
        source="project", queryset=Project.objects.none(), write_only=True, required=False, allow_null=True
    )
    owner = UserBriefSerializer(read_only=True)
    # Filled by the viewset's annotate(); instances must come from DatasetViewSet.get_queryset(). The three numbers are
    # those of the files the viewer reads: to_representation().
    file_count = serializers.IntegerField(read_only=True)
    total_size = serializers.IntegerField(read_only=True)
    version = serializers.SerializerMethodField()

    class Meta:
        model = Dataset
        fields = [
            "id", "code", "project", "project_id", "owner", "name", "kind", "description",
            "file_count", "total_size", "version", "created_at", "updated_at",
        ]
        list_serializer_class = PageOfRecords

    def get_version(self, dataset):
        return current_version(dataset)

    def datasets_shown(self, dataset):
        """For PageOfRecords: a dataset whose numbers are not the annotated ones (to_representation)."""
        return [] if getattr(dataset, "reads_all", False) else [dataset.pk]

    def to_representation(self, dataset):
        data = super().to_representation(dataset)
        if not getattr(dataset, "reads_all", False):  # annotated by the viewset: the owner and the advisors read every file
            # A project member gets the numbers of the files they read, not of all the dataset holds.
            files = read_now(self.context, [dataset.pk])[dataset.pk]
            data["file_count"], data["total_size"] = len(files), sum(size for _, _, size in files)
            data["version"] = version_read(self.context, dataset.pk)
        return data

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is None:
            fields["project_id"].queryset = scope_group(Project.objects.all(), self.context["request"].user)
        else:
            # project and kind are fixed at creation; PATCH ignores them.
            fields["project_id"].read_only = fields["kind"].read_only = True
        return fields


class DataFileSerializer(serializers.ModelSerializer):
    dataset_id = serializers.IntegerField(read_only=True)
    uploaded_by = UserBriefSerializer(read_only=True)
    download_url = serializers.SerializerMethodField()
    preview_url = serializers.SerializerMethodField()
    preview_kind = serializers.SerializerMethodField()
    # In a version a submitted record pins: no longer deletable. Context "locked": the ids, from versions.locked_file_ids.
    locked = serializers.SerializerMethodField()

    class Meta:
        model = DataFile
        fields = [
            "id", "dataset_id", "name", "size", "sha256", "uploaded_by", "uploaded_at",
            "download_url", "preview_url", "preview_kind", "locked",
        ]

    def get_locked(self, obj):
        return obj.pk in self.context.get("locked", ())

    def get_download_url(self, obj):
        return reverse("datafile-download", args=[obj.pk])

    def get_preview_url(self, obj):
        return reverse("datafile-preview", args=[obj.pk])

    def get_preview_kind(self, obj):
        return preview_kind(obj.name)
