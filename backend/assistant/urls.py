from django.urls import path

from . import views

urlpatterns = [
    path("overview/", views.Overview.as_view()),
    path("usage/", views.GroupUsage.as_view()),
    path("members/<int:pk>/", views.Grant.as_view()),
    path("conversations/", views.History.as_view()),
    path("conversations/<int:pk>/", views.ConversationDetail.as_view()),
    path("send/", views.Send.as_view()),
    path("turns/<int:pk>/stop/", views.Stop.as_view()),
    path("files/", views.Upload.as_view()),
    path("files/<int:pk>/", views.FileDetail.as_view()),
    path("files/<int:pk>/pages/<int:page>/", views.FileDetail.as_view(http_method_names=["get", "head"])),
    path("turns/<int:pk>/word/", views.ExportWord.as_view()),
]
