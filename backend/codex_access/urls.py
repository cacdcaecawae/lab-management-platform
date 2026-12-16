from django.urls import path

from . import views

urlpatterns = [
    path("overview/", views.Overview.as_view()),
    path("members/<int:pk>/", views.SetLimit.as_view()),
    path("key/", views.Key.as_view()),
    path("setup/", views.Setup.as_view()),
    path("activate/", views.Activate.as_view()),
    path("check/", views.check),
]
