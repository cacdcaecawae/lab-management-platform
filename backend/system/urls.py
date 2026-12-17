# /api/system/ — 系统管理, ops account only. See docs/api-contract.md.
from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views
from .login_events import LoginEventsView
from .modules import ModulesView
from .storage import StorageView

router = SimpleRouter()
router.register("groups", views.SystemGroupViewSet, basename="system-group")
router.register("accounts", views.AccountViewSet, basename="system-account")

urlpatterns = [
    path("modules/", ModulesView.as_view()),
    path("logins/", LoginEventsView.as_view(), name="system-login-events"),
    path("mail/", views.MailSettingsView.as_view()),
    path("mail/history/", views.MailHistoryView.as_view()),
    path("mail/test/", views.MailTestView.as_view()),
    path("storage-status/", StorageView.as_view()),
    path("version/", views.VersionView.as_view()),
    path("update/", views.UpdateView.as_view()),
    *router.urls,
]
