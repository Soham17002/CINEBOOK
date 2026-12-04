from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from movies import admin_analytics

urlpatterns = [
    path("admin/analytics/export.csv", admin_analytics.dashboard_csv, name="cinebook_admin_analytics_csv"),
    path("admin/analytics/", admin_analytics.dashboard, name="cinebook_admin_analytics"),
    path("admin/", admin.site.urls),
    path("", include("movies.urls")),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )