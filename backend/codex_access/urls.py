from django.urls import path

from . import handoff, views

urlpatterns = [
    path("overview/", views.Overview.as_view()),
    path("usage/", views.MyUsage.as_view()),
    path("activity/", views.MyActivity.as_view()),
    path("members/<int:pk>/", views.SetLimit.as_view()),
    path("members/<int:pk>/reset/", views.ResetBudget.as_view()),
    path("key/", views.Key.as_view()),
    path("assistant/", views.AssistantDownload.as_view()),
    path("assistant/mac/", views.AssistantDownload.as_view(mac=True)),
    path("dashboard/", views.Dashboard.as_view()),
    path("check/", views.check),
    path("relay/<path:endpoint>/", views.relay),
    path("handoffs/", handoff.Devices.as_view()),
    path("handoffs/claim/", handoff.Claim.as_view()),
    path("handoffs/<uuid:pk>/", handoff.Device.as_view()),
    path("handoffs/<uuid:pk>/connect/", handoff.Connect.as_view()),
]
