"""Dataset version codes, git style.

A version code is the SHA256 of the dataset's file list: one line "<file sha256>  <file name>" per file,
sorted by file name. It depends only on which files the dataset holds, not on upload order, so the same
files always give the same code. Files are never changed, so a dataset moves to a new version by gaining
files, or by its owner deleting a file that no submitted record holds (see held_versions()).

When a record (experiment, processing run) is submitted it stores {dataset id: version code} for every dataset it
cites, and a DatasetSnapshot keeps that version's exact file list. Weekly reports did so too until they became
packages (2026-12); what the old ones hold stays held.
"""

import hashlib

from django.apps import apps

from core.permissions import private_flag

from .models import DataFile, Dataset, DatasetSnapshot
from .queries import readable_files, shared_versions, versions_shared_with

# The records that pin versions on submit, named rather than imported (they sit above datasets). Their pins hold while
# the record is not a draft: a returned record clears its pins and pins again on its next submit.
PIN_HOLDERS = (("research", "Experiment"), ("research", "ProcessingRun"), ("reports", "WeeklyReport"))


def digest_of(files):
    """files: (name, sha256) pairs in any order."""
    h = hashlib.sha256()
    for name, sha256 in sorted(files):
        h.update(f"{sha256}  {name}\n".encode())
    return h.hexdigest()


def current_version(dataset):
    return digest_of((f.name, f.sha256) for f in dataset.files.all())  # .all() reuses a prefetched file list


def files_read(reader, dataset_ids):
    """{dataset id: {(name, sha256, size)}}: the files `reader` reads in each dataset now. Every file of a dataset they
    read as its owner or as an advisor; of the others the files of the versions shared with them
    (queries.shared_versions), so that the numbers a project member is shown (file count, size, current version,
    "changed") tell nothing of files they cannot open. Two queries, and four more when some are read through a
    project, however many datasets; a file is fetched once, and not at all when the reader is not shown it."""
    files = {pk: set() for pk in dataset_ids}
    whole = [pk for pk, private in Dataset.objects.filter(pk__in=list(files)).values_list("pk", private_flag(reader)) if private]
    read = [DataFile.objects.filter(dataset_id__in=whole)]
    partly = set(files) - set(whole)
    if partly:
        shared = versions_shared_with(reader, partly)
        snapshots = DatasetSnapshot.objects.filter(dataset_id__in=partly, digest__in=set().union(*shared.values()))
        # by pairs: the same code can be another dataset's version too
        ids = [pk for pk, dataset_id, digest in snapshots.values_list("pk", "dataset_id", "digest") if digest in shared[dataset_id]]
        read.append(DataFile.objects.filter(snapshots__in=ids).distinct())  # once, though in several of the versions
    for rows in read:
        for dataset_id, *file in rows.values_list("dataset_id", "name", "sha256", "size"):
            files[dataset_id].add(tuple(file))
    return files


def read_now(context, dataset_ids):
    """files_read() for a serializer, kept in its `context` for the rest of the response: a list page asks for all its
    rows at once (serializers.PageOfRecords), a single record for what its fields need, each dataset once."""
    known = context.setdefault("files_read", {})
    missing = [pk for pk in dataset_ids if pk not in known]
    if missing:
        known.update(files_read(context["request"].user, missing))
    return known


def version_of(files):
    """The version code of files_read() entries."""
    return digest_of((name, sha256) for name, sha256, _ in files)


def version_read(context, dataset_id):
    """The version code of what the viewer reads of a dataset now, worked out once per response (a page's rows, or a
    run's cited experiments, can show the same dataset many times)."""
    known = context.setdefault("versions_read", {})
    if dataset_id not in known:
        known[dataset_id] = version_of(read_now(context, [dataset_id])[dataset_id])
    return known[dataset_id]


def pinned_ids(record):
    return [int(pk) for pk in record.data_versions or {}]


def lock_datasets(dataset_ids):
    """Row locks that order a submit's pinning against a file deletion in the same datasets (held until commit).
    NO KEY UPDATE: uploads, which only reference the row, still go on meanwhile."""
    list(Dataset.objects.select_for_update(no_key=True).filter(pk__in=dataset_ids).order_by("pk").values_list("pk"))


def pin_versions(datasets, reader):
    """Snapshot each dataset as `reader`, the owner of the record being submitted, reads it now; returns
    {dataset id (str, a JSON key): version code}. One's own dataset is pinned whole. A teammate's, cited through a
    shared experiment, is pinned as far as it is shared with the reader: whoever sees the record reads the files it
    pins (queries.shared_versions), so it must not pin what the teammate added since and keeps private."""
    lock_datasets([dataset.pk for dataset in datasets])
    pins = {}
    for dataset in datasets:
        # One read: the code and the stored file list come from the same rows even if an upload is running.
        files = list(readable_files(dataset, shared_versions(reader, dataset)))
        digest = digest_of((f.name, f.sha256) for f in files)
        snapshot, created = DatasetSnapshot.objects.get_or_create(dataset=dataset, digest=digest)
        if created:
            snapshot.files.set(files)
        pins[str(dataset.pk)] = digest
    return pins


def held_versions(dataset_id):
    """The version codes of this dataset that a submitted record pins."""
    key = str(dataset_id)
    held = set()
    for app_label, model_name in PIN_HOLDERS:
        holders = apps.get_model(app_label, model_name).objects.exclude(status="draft").filter(data_versions__has_key=key)
        held.update(pins[key] for pins in holders.values_list("data_versions", flat=True))
    return held


def locked_file_ids(dataset_id):
    """Files in a version a submitted record pins: they can no longer be deleted."""
    snapshots = DatasetSnapshot.objects.filter(dataset_id=dataset_id, digest__in=held_versions(dataset_id))
    return set(DataFile.objects.filter(dataset_id=dataset_id, snapshots__in=snapshots).values_list("pk", flat=True))


def embedded(data, path):
    """The objects at a dotted path into a serialized record, through lists ("experiments.datasets")."""
    items = [data]
    for name in path.split("."):
        values = [item.get(name) for item in items]
        items = [v for value in values for v in (value if isinstance(value, list) else [value]) if v]
    return items


def add_pinned_versions(data, record, fields, context):
    """Datasets embedded in `fields` get "version" (the code pinned when the record was submitted; None for
    drafts and records submitted before versions existed) and "changed" (whoever is looking at the record reads files
    added since: version_read with the serializer's `context`).
    A field may be a dotted path (the datasets of a run's cited experiments), or (name, key): the embedded objects
    carry their dataset's id under `key` (a cited experiment's "dataset_id")."""
    pins = record.data_versions or {}
    read_now(context, pinned_ids(record))  # all the record pins in one go, not dataset by dataset
    for field in fields:
        field, key = field if isinstance(field, tuple) else (field, "id")
        for item in embedded(data, field):
            pinned = pins.get(str(item[key]))
            item["version"] = pinned
            item["changed"] = pinned is not None and version_read(context, item[key]) != pinned
    return data
