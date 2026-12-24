# Mounted at /api/agent/ — the tools themselves answer at /api/mcp/ (mcp.py).
from django.urls import path

from . import files, views

urlpatterns = [
    path("connections/", views.Connections.as_view()),
    path("connections/<int:pk>/", views.Connection.as_view()),
    path("code/", views.NewCode.as_view()),
    path("connect/", views.connect),
    path("connect.sh", views.script, {"name": "connect.sh"}),
    path("connect.ps1", views.script, {"name": "connect.ps1"}),
    path("files/week/", files.week),
    path("files/packages/<int:pk>/", files.package),
    path("files/template/", files.template),
    path("files/weekly-report/", files.HandIn.as_view()),
]
