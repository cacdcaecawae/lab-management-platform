"""The group's shared skills: how a thing is done here, written for an AI. A manager of the group or ops publishes
them; a member's client reads the text through a tool and fetches the other files to disk. Every change is a new version."""
import json
import re
import tarfile
import time
import zipfile
import zlib
from io import BytesIO

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import ResearchGroup
from core import audit
from core.exceptions import Conflict
from core.files import checked_upload, delete_on_commit, open_stored
from core.permissions import IsActiveMember, IsManager, IsSuperuser

from .models import Skill, SkillVersion

# The MCP skills extension stops at 512 files and 16 MB. A Chinese font alone is larger, and these go by our own tools.
MAX_FILES, LIMIT = 512, 50 * 1024**2
MAIN = "SKILL.md"
UNUSABLE = re.compile(r'[<>:"|?*\\\x00-\x1f\x7f]|(^|/)(\.{0,2}|[^/]*[ .]|(con|prn|aux|nul|com\d|lpt\d)(\.[^/]*)?)(/|$)', re.I)


def refuse(message):
    raise ValidationError({"file": [message]})


def unpacked(uploaded):
    """[(path, bytes)] of the files beside SKILL.md, from the zip the page makes of the chosen folder."""
    files, total, seen = [], 0, {MAIN.lower()}
    try:
        with zipfile.ZipFile(uploaded) as z:
            entries = [e for e in z.infolist() if not e.is_dir()]
            if len(entries) >= MAX_FILES:
                refuse(f"文件太多，最多 {MAX_FILES} 个")
            for entry in entries:
                name = entry.filename
                # They are written on every member's computer, and Windows folds case.
                if UNUSABLE.search(name) or len(name) > 200 or name.lower() in seen:
                    refuse(f"文件名无效或重复：{name[:200]}")
                seen.add(name.lower())
                if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    refuse("压缩包已损坏")  # Python unpacks the other methods without any limit
                with z.open(entry) as f:
                    data = f.read(LIMIT - total + 1)
                total += len(data)
                if total > LIMIT:
                    refuse(f"文件加起来超过 {LIMIT // 1024**2} MB")
                files.append((name, data))
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError, ValueError):
        refuse("压缩包已损坏")
    return files


def packed(name, description, text, files):
    """A .tar.gz: every system's own tar opens it, a zip needs another program on Linux. SKILL.md goes last: once it is in
    the folder, the rest is too."""
    head = f"---\nname: {name}\ndescription: {json.dumps(description, ensure_ascii=False)}\n---\n\n"
    out = BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for path, data in [*files, (MAIN, (head + text).encode())]:
            entry = tarfile.TarInfo(path)
            entry.size, entry.mode, entry.mtime = len(data), 0o755, int(time.time())
            tar.addfile(entry, BytesIO(data))
    return out.getvalue()


def stored_files(version):
    """[(path, bytes)] beside SKILL.md, as they were published."""
    with open_stored(version.file) as f, tarfile.open(fileobj=f, mode="r:gz") as tar:
        return [(entry.name, tar.extractfile(entry).read()) for entry in tar if entry.name != MAIN]


def text_file(version, path):
    """One file's bytes, or None. The others are passed over, not kept in memory."""
    with open_stored(version.file) as f, tarfile.open(fileobj=f, mode="r:gz") as tar:
        return next((tar.extractfile(entry).read() for entry in tar if entry.name == path != MAIN), None)


def current(group_id):
    """The newest version of each skill of the group."""
    return (SkillVersion.objects.filter(skill__group_id=group_id).select_related("skill", "author")
            .order_by("skill__name", "-number").distinct("skill__name"))


class Content(serializers.Serializer):
    description = serializers.CharField(max_length=1024)
    text = serializers.CharField(max_length=200_000, trim_whitespace=False)

    def validate_text(self, value):
        if not value.strip():
            raise ValidationError("说明书不能为空")
        return value.replace("\r\n", "\n")  # browsers send the lines of a form field with CRLF


class NewSkill(Content):
    # The prefix keeps it apart from a skill of the same purpose on the member's own computer.
    name = serializers.RegexField(r"^phase(-[a-z0-9]+)+\Z", max_length=64, error_messages={
        "invalid": "以 phase- 开头，只用小写字母、数字和单个连字符"})


def publish(skill, author, description, text, files):
    data = packed(skill.name, description, text, files)
    version = SkillVersion(
        skill=skill, author=author, description=description, text=text, size=len(data),
        files=[{"name": name, "size": len(content)} for name, content in files])
    version.file.save("skill.tar.gz", ContentFile(data), save=False)
    try:
        with transaction.atomic():
            get_object_or_404(Skill.objects.select_for_update(), pk=skill.pk)
            newest = skill.versions.first()
            version.number = newest.number + 1 if newest else 1
            version.save()
            audit.record(author, "skill", group=skill.group, before={skill.name: f"第 {newest.number} 版"} if newest else {},
                         after={skill.name: f"第 {version.number} 版"})
    except BaseException:
        version.file.delete(save=False)
        raise
    return version


def signature(version):
    return "运维" if version.author.is_superuser else version.author.display_name  # members need not learn that login name


def row(version):
    return {"id": version.skill_id, "name": version.skill.name, "description": version.description, "version": version.number,
            "files": len(version.files), "updated_at": timezone.localtime(version.created_at), "author": signature(version)}


def detail(version):
    versions = version.skill.versions.select_related("author").defer("text", "files")
    return {**row(version), "text": version.text, "files": version.files, "versions": [
        {"number": v.number, "description": v.description, "created_at": timezone.localtime(v.created_at), "author": signature(v)}
        for v in versions]}


class SkillView(APIView):
    """The group reads, its managers write. Ops do both, for the group in the address."""

    site_wide = False  # Set only by the /api/system/ URL configuration.

    def get_permissions(self):
        if self.site_wide:
            return [IsSuperuser()]
        return [IsActiveMember(), *([] if self.request.method in SAFE_METHODS else [IsManager()])]

    def initial(self, request, *args, group_id=None, **kwargs):
        super().initial(request, *args, **kwargs)
        self.group = get_object_or_404(ResearchGroup, pk=group_id) if self.site_wide else request.user.group

    def skill(self, pk, rows=Skill.objects):
        return get_object_or_404(rows.filter(group=self.group), pk=pk)


class Skills(SkillView):
    def get(self, request, **_):
        return Response([row(v) for v in current(self.group.pk).defer("text")])

    def post(self, request, **_):
        form = NewSkill(data=request.data)
        form.is_valid(raise_exception=True)
        name, given = form.validated_data.pop("name"), form.validated_data
        files = unpacked(checked_upload(request, max_size=LIMIT)[0]) if "file" in request.FILES else []
        try:
            with transaction.atomic():
                skill = Skill.objects.create(group=self.group, name=name)
                version = publish(skill, request.user, files=files, **given)
        except IntegrityError:
            raise Conflict("组里已有同名 skill，请打开它再更新", code="name_taken") from None
        return Response(detail(version), status=201)


class SkillDetail(SkillView):
    def get(self, request, pk, **_):
        return Response(detail(self.skill(pk).versions.select_related("skill", "author").first()))

    def delete(self, request, pk, **_):
        with transaction.atomic():
            skill = self.skill(pk, Skill.objects.select_for_update())
            versions = list(skill.versions.defer("text"))
            audit.record(request.user, "skill", group=self.group, before={skill.name: f"第 {versions[0].number} 版"},
                         after={skill.name: "已删除"})
            delete_on_commit([v.file for v in versions])
            skill.delete()
        return Response(status=204)


class SkillVersions(SkillView):
    """A new version: the changed text, and other files only when a folder was chosen. Or an earlier one once more."""

    def post(self, request, pk, **_):
        skill = self.skill(pk)
        if "restore" in request.data:
            number = serializers.IntegerField().run_validation(request.data["restore"])
            old = get_object_or_404(skill.versions, number=number)
            given = {"description": old.description, "text": old.text, "files": stored_files(old)}
        else:
            form = Content(data=request.data)
            form.is_valid(raise_exception=True)
            given = {**form.validated_data, "files": unpacked(checked_upload(request, max_size=LIMIT)[0])
                     if "file" in request.FILES else stored_files(skill.versions.first())}
        return Response(detail(publish(skill, request.user, **given)), status=201)


def introduction(user):
    """What a client learns on connecting: without it nothing would make the model look for a skill."""
    rows = [f"{v.skill.name}（{v.description[:60]}）" for v in current(user.group_id).defer("text", "files")[:30]]
    if not rows:
        return ""
    return (f"课题组共享的 skill（做某件事的说明书）：{'；'.join(rows)}。要做这些事，或用户提到组里的做法时，"
            "先用 read_group_skill 读全文再动手。名单会更新，用 list_group_skills 看最新的。")


def one(user, name):
    version = current(user.group_id).filter(skill__name=name).first()
    if not version:
        raise Http404
    return version
