from django.contrib import admin
from django.urls import include, path, re_path

from agent_access import oauth, skills
from agent_access.mcp import endpoint as mcp
from codex_access.first_use import ConfirmFirstUse, FirstUseHolds
from codex_access import views as codex
from system.ai import GroupHealth
from workbench.storage import GroupStorageView, OpsStorageView
from workbench.search import SearchView
from workbench.suggestions import SuggestionsView
from workbench.views import DashboardView

admin.site.site_header = admin.site.site_title = "Phase 后台"
# Like the business API: the one-time password from the installer is changed in the web UI first.
_admin_permission = admin.site.has_permission
admin.site.has_permission = lambda request: _admin_permission(request) and not request.user.must_change_password

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/ai/", include("assistant.urls")),
    path("api/ai/management/health/", GroupHealth.as_view()),
    path("api/dashboard/", DashboardView.as_view()),
    path("api/", include("core.notification_urls")),
    path("api/search/", SearchView.as_view(), name="global-search"),
    path("api/suggestions/<str:field>/", SuggestionsView.as_view(), name="suggestions"),
    path("api/members/", include("accounts.member_urls")),
    path("api/system/storage/", OpsStorageView.as_view(), name="ops-storage"),
    path("api/system/ai/first-use/", FirstUseHolds.as_view()),
    path("api/system/ai/first-use/<int:pk>/", ConfirmFirstUse.as_view()),
    path("api/system/ai/dashboard/", codex.Dashboard.as_view(site_wide=True)),
    path("api/system/ai/overview/", codex.Overview.as_view(site_wide=True)),
    path("api/system/ai/groups/<int:group_id>/members/<int:pk>/", codex.SetLimit.as_view(site_wide=True)),
    path("api/system/ai/groups/<int:group_id>/members/<int:pk>/reset/", codex.ResetBudget.as_view(site_wide=True)),
    path("api/system/groups/<int:group_id>/skills/", skills.Skills.as_view(site_wide=True)),
    path("api/system/groups/<int:group_id>/skills/<int:pk>/", skills.SkillDetail.as_view(site_wide=True)),
    path("api/system/groups/<int:group_id>/skills/<int:pk>/versions/", skills.SkillVersions.as_view(site_wide=True)),
    path("api/storage-usage/", GroupStorageView.as_view(), name="group-storage-usage"),
    path("api/system/", include("system.urls")),
    path("api/", include("projects.urls")),
    path("api/", include("datasets.urls")),
    path("api/", include("research.urls")),
    path("api/", include("reports.urls")),
    path("api/", include("equipment.urls")),
    path("api/", include("inventory.urls")),
    path("api/", include("procurement.urls")),
    path("api/", include("knowledge.urls")),
    path("api/", include("meetings.urls")),
    path("api/", include("achievements.urls")),
    path("api/", include("specimens.urls")),
    path("_internal/codex/check/", codex.check, {"exchange": True}),
    path("api/codex/", include("codex_access.urls")),
    re_path(r"^api/mcp/?$", mcp),
    re_path(r"^\.well-known/oauth-protected-resource(?:/api/mcp/?)?$", oauth.protected_resource),
    path(".well-known/oauth-authorization-server", oauth.server),
    path("api/agent/", include("agent_access.urls")),
]
