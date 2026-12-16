"""Verification seed for verify-lab: scaffolding, not product code.

Run through launch.sh (manage.py shell). Every account uses PASSWORD below.
"""

import os
import re

from django.conf import settings

from accounts.models import ResearchGroup, User
from projects.models import Project

name = settings.DATABASES["default"]["NAME"]
run = os.environ.get("VERIFY_RUN", "")
ci = os.environ.get("GITHUB_ACTIONS") == "true" and name == "lab_verify" and not run
if not ci and not (re.fullmatch("[0-9a-f]{16}", run) and name == f"lab_verify_{run}"):
    raise SystemExit("seed.py only runs against a verification database")

PASSWORD = "Verify-2026!"

group = ResearchGroup.objects.create(name="验证课题组")
other_group = ResearchGroup.objects.create(name="外组")


def make(username, name, grp, role=User.Role.STUDENT, must_change=False, **tags):
    return User.objects.create_user(
        username=username, password=PASSWORD, name=name, group=grp, role=role, must_change_password=must_change, **tags
    )


s_a = make("s_a", "学生甲", group)
s_b = make("s_b", "学生乙", group)
make("s_new", "新同学", group, must_change=True)
make("mgr", "管理员甲", group, is_manager=True)  # a student with the 管理员 tag
make("adv", "导师甲", group, User.Role.ADVISOR, is_approver=True)
make("x_mgr", "外组管理员", other_group, is_manager=True)
# the ops account: a superuser without a group, which only sees 系统管理
User.objects.create_superuser("ops", password=PASSWORD, name="运维", must_change_password=False)

project = Project.objects.create(group=group, name="导波螺栓松动", leader=s_a, stage="重复性验证")
project.members.set([s_a, s_b])

print(f"seeded {User.objects.count()} users, {Project.objects.count()} project")
