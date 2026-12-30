# Mounted at /api/agent/ — the tools themselves answer at /api/mcp (mcp.py), the two metadata files under /.well-known/.
from django.urls import path

from . import files, oauth, skills, views

urlpatterns = [
    path("connections/", views.Connections.as_view()),
    path("connections/<uuid:pk>/", views.Connection.as_view()),
    path("authorize/", views.Authorize.as_view()),
    path("register/", oauth.register),
    path("token/", oauth.token),
    path("revoke/", oauth.revoke),
    path("skills/", skills.Skills.as_view()),
    path("skills/<int:pk>/", skills.SkillDetail.as_view()),
    path("skills/<int:pk>/versions/", skills.SkillVersions.as_view()),
    path("files/week/", files.week),
    path("files/skill/", files.skill),
    path("files/packages/<int:pk>/", files.package),
    path("files/template/", files.template),
    path("files/weekly-report/", files.HandIn.as_view()),
]
