# Mounted at /api/ — see docs/api-contract.md for the routes this app owns.
from rest_framework.routers import SimpleRouter

from .views import ReportFileViewSet, ReportPackageViewSet, WeeklyReportViewSet

router = SimpleRouter()
router.register("reports", WeeklyReportViewSet, basename="report")
router.register("report-packages", ReportPackageViewSet, basename="report-package")
router.register("report-files", ReportFileViewSet, basename="report-file")
urlpatterns = router.urls
