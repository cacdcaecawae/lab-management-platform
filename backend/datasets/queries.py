"""Who sees a dataset and its files: the owner and the group's advisors (core.permissions.scope_private), plus the
current members of a project whose submitted experiment or processing run holds the dataset (as
core.permissions.scope_research does for the records themselves). The owner and the advisors read every file; a
project member reads the versions that the submitted records they see pin (shared_versions)."""

from django.apps import apps
from django.db.models import Q

from core.permissions import SUBMITTED, member, private_q, project_member_q, scope_research

from .models import DataFile, Dataset

# Reverse relations from a dataset to the records holding it, named rather than imported (research sits above): an
# experiment's own raw data and the datasets it linked earlier; a run's script and result files and its earlier inputs.
HOLDERS = ("raw_of", "experiments", "script_of_runs", "produced_by_runs", "used_by_runs")
# The records a project shares once submitted, named for the same reason. Each pins the versions of what it cites.
SHARED_RECORDS = (("research", "Experiment"), ("research", "ProcessingRun"))


def shared_dataset_ids(user):
    """Subqueries of the datasets held by a record shared with the user, one per kind of holder."""
    return [
        Dataset.objects.filter(project_member_q(user, f"{holder}__project"), **{f"{holder}__status": SUBMITTED}).values("pk")
        for holder in HOLDERS
    ]


def scope_datasets(queryset, user, owner_field="owner", dataset_field="pk"):
    """Datasets (owner_field="owner") or their files (owner_field="dataset__owner", dataset_field="dataset_id").
    Which files of a visible dataset a project member reads: shared_versions()."""
    if not member(user):
        return queryset.none()
    visible = private_q(user, owner_field)
    for ids in shared_dataset_ids(user):
        visible |= Q(**{f"{dataset_field}__in": ids})
    return queryset.filter(visible)


def shared_versions(user, dataset):
    """Which files of a dataset the user sees (scope_datasets) they read. None: all of them, for the owner and the
    group's advisors. Else the version codes pinned by the submitted records the user sees (their own, or shared with
    them by a project): a project member reads what was submitted, not what was uploaded since. A folder can be written
    through another record that is not shared (a copied run shares its source's scripts; older records linked one
    dataset from several records), so a file added that way stays private until a record the reader sees pins it.
    A record pins only what its own owner reads (versions.pin_versions), so no pin hands on a file kept private."""
    if Dataset.objects.filter(private_q(user), pk=dataset.pk).exists():
        return None
    return versions_shared_with(user, [dataset.pk])[dataset.pk]


def versions_shared_with(user, dataset_ids):
    """{dataset id: the version codes pinned by the submitted records the user sees}, in two queries however many
    datasets: shared_versions() for datasets already known not to be read privately."""
    keys = {str(pk) for pk in dataset_ids}
    versions = {pk: set() for pk in dataset_ids}
    for app_label, model_name in SHARED_RECORDS:
        records = scope_research(apps.get_model(app_label, model_name).objects.all(), user)
        shared = records.filter(status=SUBMITTED, data_versions__has_any_keys=list(keys))
        for pins in shared.values_list("data_versions", flat=True):
            for key in keys & pins.keys():
                versions[int(key)].add(pins[key])
    return versions


def readable_files(dataset, shared):
    """The dataset's files for a reader with these shared_versions()."""
    files = DataFile.objects.filter(dataset=dataset)
    return files if shared is None else files.filter(snapshots__digest__in=shared).distinct()
