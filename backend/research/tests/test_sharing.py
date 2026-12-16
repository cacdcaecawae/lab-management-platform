"""P1-3: a submitted experiment or processing run of a project is read by the project's current members (the leader
included): the record, its files and photos. Drafts and records without a project stay with the owner and the
group's advisors; nobody but the owner writes."""

import datetime
import io
import zipfile

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext

from conftest import make_user
from core.models import ModuleSettings
from datasets.versions import pin_versions
from projects.models import Project
from reports.models import WeeklyReport
from research.models import Experiment, ExperimentPhoto, ProcessingRun, RecordStatus

from .factories import add_file, make_dataset, make_experiment, make_run

pytestmark = pytest.mark.django_db


@pytest.fixture(params=["experiments", "runs"])
def resource(request):
    return request.param


def test_stale_project_never_overwrites_or_submits_to_a_different_audience(api, resource, student_a, student_b, project):
    client = api(student_a)
    record = (make_experiment if resource == "experiments" else make_run)(student_a, project)
    url = f"/api/{resource}/{record.pk}/"
    other = Project.objects.create(group=student_a.group, name="另一项目", leader=student_b)
    first = {"project_id_seen": project.pk}
    assert client.patch(url, {**first, "project_id": other.pk}, format="json").status_code == 200
    ModuleSettings.objects.create(pk=1, enabled=["research"])
    # A second tab can save before our PATCH or between PATCH and submit.
    stale = client.patch(url, {**first, "title": "过期窗口"}, format="json")
    assert stale.status_code == 409 and stale.data["code"] == "stale_project"
    for body in (first, {"project_id_seen": None}, {}):
        result = client.post(url + "submit/", body, format="json")
        assert result.status_code == 409 and result.data["code"] == "stale_project"
    record.refresh_from_db()
    assert record.status == "draft" and not record.data_versions and record.title != "过期窗口"
    assert api(student_b).get(url).status_code == 404
    assert client.post(url + "submit/", {"project_id_seen": other.pk}, format="json").status_code == 200
    assert api(student_b).get(url).status_code == 200


def test_explicitly_unshared_submission_requires_the_record_to_still_be_unshared(api, resource, student_a):
    record = (make_experiment if resource == "experiments" else make_run)(student_a, None)
    url = f"/api/{resource}/{record.pk}/submit/"
    client = api(student_a)
    ModuleSettings.objects.create(pk=1, enabled=["research"])
    assert client.post(url, {"project_id_seen": False}, format="json").status_code == 400
    assert client.post(url, {"project_id_seen": None}, format="json").status_code == 200


def submitted(record):
    """As the submit endpoint leaves a record: submitted, with the versions of the files it cites pinned."""
    pins = pin_versions(record.cited_datasets(), record.owner)
    type(record).objects.filter(pk=record.pk).update(status=RecordStatus.SUBMITTED, data_versions=pins)
    return record


def own_files(record):
    return record.dataset if isinstance(record, Experiment) else record.output_dataset


@pytest.fixture
def shared(resource, student_a, project):
    """student_a's submitted record of `project` (members student_a, student_b), with one file of its own."""
    record = (make_experiment if resource == "experiments" else make_run)(student_a, project)
    add_file(own_files(record))
    return submitted(record)


def test_project_members_read_a_submitted_record_and_its_files(api, resource, shared, student_b):
    data_file = own_files(shared).files.get()
    client = api(student_b)
    assert client.get(f"/api/{resource}/{shared.pk}/").status_code == 200
    assert client.get(f"/api/{resource}/{shared.pk}/history/").status_code == 200
    assert [r["id"] for r in client.get(f"/api/{resource}/").json()["results"]] == [shared.pk]
    assert [r["id"] for r in client.get(f"/api/{resource}/", {"owner": shared.owner_id}).json()["results"]] == [shared.pk]
    dataset = own_files(shared)
    assert client.get(f"/api/datasets/{dataset.pk}/").status_code == 200
    assert [f["id"] for f in client.get(f"/api/datasets/{dataset.pk}/files/").json()] == [data_file.pk]
    assert client.get(f"/api/files/{data_file.pk}/download/").status_code == 200
    assert client.get(f"/api/datasets/{dataset.pk}/download-zip/").status_code == 200


def test_project_members_do_not_write_it(api, resource, shared, student_b):
    client = api(student_b)
    url = f"/api/{resource}/{shared.pk}/"
    assert client.patch(url, {"title": "x"}, format="json").status_code == 403
    assert client.delete(url).status_code == 403
    assert client.post(f"{url}submit/").status_code == 403
    assert client.post(f"{url}return/", {"reason": "x"}, format="json").status_code == 403
    dataset = own_files(shared)
    data_file = dataset.files.get()
    response = client.post(f"/api/datasets/{dataset.pk}/files/", {"file": SimpleUploadedFile("x.csv", b"x")}, format="multipart")
    assert response.status_code == 403
    assert client.delete(f"/api/files/{data_file.pk}/").status_code == 403


def test_drafts_and_records_without_a_project_are_not_shared(api, resource, student_a, student_b, project):
    make = make_experiment if resource == "experiments" else make_run
    draft = make(student_a, project)
    no_project = submitted(make(student_a, None))
    client = api(student_b)
    for record in (draft, no_project):
        assert client.get(f"/api/{resource}/{record.pk}/").status_code == 404
        assert client.get(f"/api/datasets/{own_files(record).pk}/").status_code == 404
    assert client.get(f"/api/{resource}/").json()["count"] == 0


def test_only_current_members_and_the_leader_read(api, resource, shared, group, student_a, student_b, manager, other_advisor, project):
    # the group's 管理员 who is not in the project, and another group's advisor: as before, nothing
    for outsider in (manager, other_advisor):
        assert api(outsider).get(f"/api/{resource}/{shared.pk}/").status_code == 404
    # a member who leaves the project loses it
    project.members.remove(student_b)
    assert api(student_b).get(f"/api/{resource}/{shared.pk}/").status_code == 404
    # a leader is a member even if left out of the member list
    leader = make_user("leader", group)
    Project.objects.filter(pk=project.pk).update(leader=leader)
    assert api(leader).get(f"/api/{resource}/{shared.pk}/").status_code == 200


def test_a_returned_record_is_private_again(api, resource, shared, student_b, advisor):
    assert api(advisor).post(f"/api/{resource}/{shared.pk}/return/", {"reason": "补参数"}, format="json").status_code == 200
    assert api(student_b).get(f"/api/{resource}/{shared.pk}/").status_code == 404


def test_project_members_see_the_photos_of_a_shared_experiment(api, student_a, student_b, project):
    experiment = make_experiment(student_a, project)
    photo = ExperimentPhoto(experiment=experiment, name="现场.jpg", size=3, uploaded_by=student_a)
    photo.file.save("现场.jpg", ContentFile(b"jpg"), save=True)
    url = f"/api/experiment-photos/{photo.pk}/file/"
    assert api(student_b).get(url).status_code == 404
    submitted(experiment)
    assert api(student_b).get(url).status_code == 200
    assert api(student_b).delete(f"/api/experiment-photos/{photo.pk}/").status_code == 403


def test_teammates_cite_a_shared_experiment_in_their_own_run(api, student_a, student_b, project, advisor):
    theirs = submitted(make_experiment(student_a, project))
    draft = make_experiment(student_a, project, title="草稿")
    client = api(student_b)
    response = client.post("/api/runs/", {"title": "复现", "experiment_ids": [draft.pk]}, format="json")
    assert response.status_code == 400 and "experiment_ids" in response.json()["errors"]
    response = client.post("/api/runs/", {"title": "复现", "experiment_ids": [theirs.pk], "method": "x", "conclusion": "y"}, format="json")
    assert response.status_code == 201, response.json()
    run_id = response.json()["id"]
    # returned to draft before the run is submitted: the draft still saves (the page saves before submitting) ...
    api(advisor).post(f"/api/experiments/{theirs.pk}/return/", {"reason": "补参数"}, format="json")
    assert client.patch(f"/api/runs/{run_id}/", {"experiment_ids": [theirs.pk]}, format="json").status_code == 200
    # ... but may not pin a record its owner can no longer see, nor take on another one
    response = client.post(f"/api/runs/{run_id}/submit/")
    assert response.status_code == 400
    assert theirs.code in response.json()["errors"]["experiments"][0]
    response = client.patch(f"/api/runs/{run_id}/", {"experiment_ids": [theirs.pk, draft.pk]}, format="json")
    assert response.status_code == 400 and "experiment_ids" in response.json()["errors"]


def test_references_list_runs_and_reports_citing_the_experiment(api, student_a, student_b, project, advisor):
    experiment = submitted(make_experiment(student_a, project))
    mine = make_run(student_a, project)
    mine.experiments.add(experiment)
    teammate = submitted(make_run(student_b, project))
    teammate.experiments.add(experiment)
    report = WeeklyReport.objects.create(owner=student_a, week_start=datetime.date(2026, 11, 16))
    report.experiments.add(experiment)
    url = f"/api/datasets/{experiment.dataset_id}/references/"

    refs = api(advisor).get(url).json()
    assert [e["id"] for e in refs["experiments"]] == [experiment.pk]  # the record holding these files
    assert {r["id"]: r["roles"] for r in refs["runs"]} == {mine.pk: ["input"], teammate.pk: ["input"]}
    assert [r["id"] for r in refs["reports"]] == [report.pk]
    # student_b sees the shared run but not student_a's draft run or weekly report
    refs = api(student_b).get(url).json()
    assert [r["id"] for r in refs["runs"]] == [teammate.pk] and refs["reports"] == []


def zip_names(response):
    return sorted(zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content))).namelist())


def upload(client, dataset, name):
    body = {"file": SimpleUploadedFile(name, name.encode())}
    response = client.post(f"/api/datasets/{dataset.pk}/files/", body, format="multipart")
    assert response.status_code == 201, response.json()
    return response.json()[0]["id"]


def test_a_file_added_through_a_private_copy_stays_private(api, student_a, student_b, advisor, project):
    """A copied run shares its source's scripts. What the owner uploads through the copy is in no version that a record
    shared with the source's project pins, so its members do not read it: list, file, preview, download, ZIP, version."""
    source = make_run(student_a, project)
    scripts = source.script_dataset
    original = add_file(scripts, "original.py", b"print(1)\n")
    owner, peer = api(student_a), api(student_b)
    assert owner.post(f"/api/runs/{source.pk}/submit/").status_code == 200
    body = {"title": "复制", "script_dataset_id": scripts.pk, "experiment_ids": [source.experiments.get().pk], "conclusion": "待定"}
    copy = owner.post("/api/runs/", body, format="json").json()
    assert copy["project"] is None and copy["script_dataset"]["id"] == scripts.pk
    added = upload(owner, scripts, "draft-only.py")

    files = f"/api/datasets/{scripts.pk}/files/"
    assert peer.get(f"/api/runs/{copy['id']}/").status_code == 404
    assert [f["id"] for f in peer.get(files).json()] == [original.pk]
    for url in (f"/api/files/{added}/", f"/api/files/{added}/download/", f"/api/files/{added}/preview/"):
        assert peer.get(url).status_code == 404, url
    assert peer.get(f"/api/files/{original.pk}/download/").status_code == 200
    assert zip_names(peer.get(f"/api/datasets/{scripts.pk}/download-zip/")) == ["original.py"]
    # the owner and the group's advisor read every file
    for client in (owner, api(advisor)):
        assert len(client.get(files).json()) == 2
        assert client.get(f"/api/files/{added}/download/").status_code == 200

    # submitted without a project, the copy pins a version nobody else is shown
    assert owner.post(f"/api/runs/{copy['id']}/submit/").status_code == 200
    private = ProcessingRun.objects.get(pk=copy["id"]).data_versions[str(scripts.pk)]
    assert len(owner.get(files, {"version": private}).json()) == 2
    assert peer.get(files, {"version": private}).status_code == 404
    assert peer.get(f"/api/datasets/{scripts.pk}/download-zip/", {"version": private}).status_code == 404
    assert [f["id"] for f in peer.get(files).json()] == [original.pk]


def test_a_later_submit_in_the_project_shares_what_was_added(api, student_a, student_b, project):
    source = make_run(student_a, project)
    scripts = source.script_dataset
    add_file(scripts, "original.py", b"print(1)\n")
    owner, peer = api(student_a), api(student_b)
    assert owner.post(f"/api/runs/{source.pk}/submit/").status_code == 200
    body = {"title": "复制", "project_id": project.pk, "script_dataset_id": scripts.pk,
            "experiment_ids": [source.experiments.get().pk], "conclusion": "待定"}
    copy = owner.post("/api/runs/", body, format="json").json()
    added = upload(owner, scripts, "second.py")
    assert peer.get(f"/api/files/{added}/download/").status_code == 404  # the copy is still a draft
    assert owner.post(f"/api/runs/{copy['id']}/submit/").status_code == 200
    assert peer.get(f"/api/files/{added}/download/").status_code == 200
    assert zip_names(peer.get(f"/api/datasets/{scripts.pk}/download-zip/")) == ["original.py", "second.py"]


def test_a_dataset_linked_by_older_records_shares_what_the_shared_one_pinned(api, student_a, student_b, project):
    """Before records held their own files several of them could link one dataset: a file added to it after the
    project's record was submitted is not that record's."""
    data = make_dataset(student_a, project)
    first = add_file(data, "a.csv")
    final = make_experiment(student_a, project)
    final.datasets.add(data)
    make_experiment(student_a, None, title="另一个项目的草稿").datasets.add(data)
    assert api(student_a).post(f"/api/experiments/{final.pk}/submit/").status_code == 200
    later = add_file(data, "b.csv")
    peer = api(student_b)
    assert [f["id"] for f in peer.get(f"/api/datasets/{data.pk}/files/").json()] == [first.pk]
    assert peer.get(f"/api/files/{later.pk}/download/").status_code == 404
    assert len(api(student_a).get(f"/api/datasets/{data.pk}/files/").json()) == 2


@pytest.mark.parametrize("in_project", [True, False])
def test_a_teammates_run_pins_what_was_shared_of_the_data_it_cites(api, student_a, student_b, project, in_project):
    """student_b cites student_a's shared experiment after student_a added a file to its raw data. The run pins the
    files student_b reads: pinned whole, the run would hand the later file on to everyone who sees the run."""
    experiment = make_experiment(student_a, project)
    data = experiment.dataset
    first = add_file(data, "a.csv")
    assert api(student_a).post(f"/api/experiments/{experiment.pk}/submit/").status_code == 200
    later = add_file(data, "b.csv")
    peer = api(student_b)
    body = {"title": "复现", "project_id": project.pk if in_project else None, "experiment_ids": [experiment.pk],
            "method": "Origin 取峰值", "conclusion": "一致"}
    run = peer.post("/api/runs/", body, format="json").json()
    response = peer.post(f"/api/runs/{run['id']}/submit/")
    assert response.status_code == 200, response.json()
    pinned = response.json()["experiments"][0]["version"]
    files = f"/api/datasets/{data.pk}/files/"
    assert [f["id"] for f in peer.get(files, {"version": pinned}).json()] == [first.pk]  # their own run's version opens
    assert [f["id"] for f in peer.get(files).json()] == [first.pk]
    assert peer.get(f"/api/files/{later.pk}/download/").status_code == 404
    # nothing student_b reads was added since: the later file is the owner's, who is told when the run is shared
    assert response.json()["experiments"][0]["changed"] is False
    if in_project:
        assert api(student_a).get(f"/api/runs/{run['id']}/").json()["experiments"][0]["changed"] is True


def test_a_project_member_gets_the_numbers_of_the_files_they_read(api, student_a, student_b, advisor, project):
    """File count, size, current version and "changed" describe the files the viewer reads: a project member is not
    told that the owner added a file after the submit."""
    experiment = make_experiment(student_a, project)
    data = experiment.dataset
    add_file(data, "a.csv", b"12345")
    assert api(student_a).post(f"/api/experiments/{experiment.pk}/submit/").status_code == 200
    pinned = Experiment.objects.get(pk=experiment.pk).data_versions[str(data.pk)]
    add_file(data, "b.csv", b"1234567")

    def numbers(user):
        client = api(user)
        dataset = client.get(f"/api/datasets/{data.pk}/").json()
        listed = client.get("/api/datasets/").json()["results"][0]
        record = client.get(f"/api/experiments/{experiment.pk}/").json()
        row = client.get("/api/experiments/").json()["results"][0]
        assert (listed["file_count"], listed["total_size"], listed["version"]) == (dataset["file_count"], dataset["total_size"], dataset["version"])
        return dataset["file_count"], dataset["total_size"], dataset["version"] == pinned, record["file_count"], row["file_count"], record["dataset"]["changed"]

    assert numbers(student_b) == (1, 5, True, 1, 1, False)
    for reader in (student_a, advisor):
        assert numbers(reader) == (2, 12, False, 2, 2, True)


def test_a_run_citing_more_of_a_teammates_experiments_costs_no_more_queries(api, student_a, student_b, project):
    def queries_for(cited):
        experiments = [make_experiment(student_a, project, title=f"共享 {i}") for i in range(cited)]
        for experiment in experiments:
            add_file(experiment.dataset)
            submitted(experiment)
        run = make_run(student_b, project)
        run.experiments.set(experiments)
        submitted(run)
        client = api(student_b)
        with CaptureQueriesContext(connection) as captured:
            data = client.get(f"/api/runs/{run.pk}/").json()
        assert [e["changed"] for e in data["experiments"]] == [False] * cited
        return len(captured)

    assert queries_for(4) == queries_for(1)


@pytest.mark.parametrize("viewer", ["student_a", "student_b", "advisor"])
def test_lists_cost_the_same_queries_however_many_submitted_rows(api, request, student_a, student_b, project, viewer):
    """The owner, a project member and an advisor: what each reads of the page's datasets is asked once for the page."""
    reader = request.getfixturevalue(viewer)
    urls = ("/api/experiments/", "/api/runs/", "/api/datasets/")

    def one_more():  # student_a's shared experiment with a file added since, cited by a run of student_b
        experiment = make_experiment(student_a, project, title="共享")
        add_file(experiment.dataset, "a.csv")
        submitted(experiment)
        add_file(experiment.dataset, "b.csv", b"later")
        run = make_run(student_b, project)
        run.experiments.set([experiment])
        submitted(run)

    def queries():
        client, counts = api(reader), []
        for url in urls:
            with CaptureQueriesContext(connection) as captured:
                assert client.get(url).status_code == 200
            counts.append(len(captured))
        return counts

    one_more()
    few = queries()
    for _ in range(3):
        one_more()
    assert queries() == few


def test_the_owners_lists_pay_no_query_per_row_for_these_numbers(api, student_a, project, django_assert_max_num_queries):
    for _ in range(4):
        add_file(make_experiment(student_a, project).dataset)
    client = api(student_a)
    with django_assert_max_num_queries(7 + 1) as queries:  # as research/tests/test_experiments.py counts them
        assert [row["file_count"] for row in client.get("/api/experiments/").json()["results"]] == [1, 1, 1, 1]
    assert sum("core_modulesettings" in q["sql"] for q in queries) == 1
    with django_assert_max_num_queries(5 + 1) as queries:  # session + user + count + page + files prefetch
        assert [row["file_count"] for row in client.get("/api/datasets/").json()["results"]] == [1, 1, 1, 1]
    assert sum("core_modulesettings" in q["sql"] for q in queries) == 1
