# Mounted at /api/agent/ — the tools themselves answer at /api/mcp (mcp.py), the two metadata files under /.well-known/.
from django.urls import path

from . import files, oauth, views

urlpatterns = [
    path("connections/", views.Connections.as_view()),
    path("connections/<uuid:pk>/", views.Connection.as_view()),
    path("authorize/", views.Authorize.as_view()),
    path("register/", oauth.register),
    path("token/", oauth.token),
    path("revoke/", oauth.revoke),
    path("files/week/", files.week),
    path("files/packages/<int:pk>/", files.package),
    path("files/template/", files.template),
    path("files/weekly-report/", files.HandIn.as_view()),
]
