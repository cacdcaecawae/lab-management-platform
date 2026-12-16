"""Dataset version codes, git style.

A version code is the SHA256 of the dataset's file list: one line "<file sha256>  <file name>" per file,
sorted by file name. It depends only on which files the dataset holds, not on upload order, so the same
files always give the same code. Files are never changed, so a dataset moves to a new version by gaining
files, or by its owner deleting a file that no submitted record holds (see held_versions()).

When a record (experiment, processing run, weekly report) is submitted it stores {dataset id: version code}
for every dataset it cites, and a DatasetSnapshot keeps that version's exact file list.
"""

import hashlib
from collections import defaultdict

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


def current_versions(dataset_ids, reader):
    """{dataset id: version code of the files `reader` reads now}: every file of a dataset they read as its owner or
    as an advisor, in one query for all of those; else the files of the versions shared with them
    (queries.shared_versions), so a project member is not told of files they cannot open: three more queries, however
    many such datasets (a run may cite many of a teammate's experiments)."""
    files, partly = defaultdict(set), set()
    rows = DataFile.objects.filter(dataset_id__in=dataset_ids).values_list(
        "dataset_id", "name", "sha256", private_flag(reader, "dataset__owner")
    )
    for dataset_id, name, sha256, private in rows:
        if private:
            files[dataset_id].add((name, sha256))
        else:
            partly.add(dataset_id)
    if partly:
        shared = versions_shared_with(reader, partly)
        rows = DataFile.objects.filter(dataset_id__in=partly, snapshots__digest__in=set().union(*shared.values()))
        for dataset_id, name, sha256, digest in rows.values_list("dataset_id", "name", "sha256", "snapshots__digest"):
            if digest in shared[dataset_id]:  # the same code can be another dataset's version too
                files[dataset_id].add((name, sha256))
    return {pk: digest_of(files[pk]) for pk in dataset_ids}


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


def add_pinned_versions(data, record, fields, reader):
    """Datasets embedded in `fields` get "version" (the code pinned when the record was submitted; None for
    drafts and records submitted before versions existed) and "changed" (`reader`, who is looking at the record, reads
    files added since: current_versions).
    A field may be a dotted path (the datasets of a run's cited experiments), or (name, key): the embedded objects
    carry their dataset's id under `key` (a cited experiment's "dataset_id").
    shortcut: one query per submitted record (four when it pins data the reader reads through a project), so list
    pages pay that per row; fine at page size 20."""
    pins = record.data_versions or {}
    current = current_versions([int(pk) for pk in pins], reader) if pins else {}
    for field in fields:
        field, key = field if isinstance(field, tuple) else (field, "id")
        for item in embedded(data, field):
            pinned = pins.get(str(item[key]))
            item["version"] = pinned
            item["changed"] = pinned is not None and current.get(item[key]) != pinned
    return data
