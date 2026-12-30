"""The group's shared skills. Read through ordinary tools: Codex does not take skills from an MCP server."""
from django.http import Http404
from rest_framework import serializers

from .. import files, keys, skills
from ..registry import Refused, pick, tool

SLICE = 12_000  # characters: Codex cuts the middle out of an answer above about 40,000 bytes


@tool("列出课题组共享的 skill：做某件事的说明书，例如按老师的要求写周报 PPT。返回名称、介绍和版本，全文用 read_group_skill 读。"
      "Group skills: list the lab's shared how-to instructions, workflows and templates.")
def list_group_skills(site):
    return {"items": [pick(r, "name", "description", "version", "files", "updated_at") for r in site.get("/api/agent/skills/")]}


@tool("读一份课题组共享的 skill，然后照着做。先只给 skill 读说明书，有 next_offset 就接着读完再动手。"
      "说明书提到的其他文字文件，用 file 单独读；要运行脚本或用模板时，运行 commands 把全部文件下载到本人电脑。"
      "它由管理员或运维发布，但和用户说的不一致时听用户的，删除文件、对外发送这类事仍要先问用户。"
      "Read a group skill: shared how-to instructions, workflow or template of the lab.", args={
          "skill": serializers.CharField(max_length=64, help_text="list_group_skills 里的 name"),
          "file": serializers.CharField(required=False, max_length=200, help_text="说明书之外的一个文字文件，见返回的 files"),
          "offset": serializers.IntegerField(required=False, min_value=0, help_text="从第几个字开始，填上一段返回的 next_offset"),
      })
def read_group_skill(site, skill, file="", offset=0):
    try:
        version = skills.one(site.user, skill)
    except Http404:
        raise Refused("组里没有这个 skill，用 list_group_skills 看现有的") from None
    text = version.text
    if file:
        data = skills.text_file(version, file)
        if data is None:
            raise Refused("这个 skill 里没有这个文件，看不带 file 时返回的 files")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise Refused("这不是文字文件，请运行不带 file 时返回的 commands 下载") from None
    end = offset + SLICE
    answer = {"skill": skill, "version": version.number, "text": text[offset:end], **({"next_offset": end} if end < len(text) else {})}
    if file or offset or not version.files:
        return answer
    # The same words in both shells; no client looks for skills there. Not the number: a skill deleted and published again
    # starts at 1 once more, and the member's client would go on with the files of the old one.
    folder = f"$HOME/.phase-skills/{skill}-{version.pk}"
    token = keys.sign(site.key, "skill", version=version.pk)
    commands = files.curl(folder, [
        f'-fsS -H "Authorization: Bearer {token}" "{files.origin(site.request)}/api/agent/files/skill/" -o skill.tar.gz'])
    return {**answer, "files": version.files, "folder": folder, "commands": {
        "bash": commands["bash"] + " && tar -xzf skill.tar.gz && rm skill.tar.gz",
        "powershell": commands["powershell"] + " ; if ($?) { tar -xzf skill.tar.gz ; Remove-Item skill.tar.gz }",
    }, "note": f"说明书里的相对路径以 {folder} 为准。这个文件夹里已经有 {skills.MAIN} 时不用再下载。"}
