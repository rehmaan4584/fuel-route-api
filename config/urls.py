from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("routing.urls")),
    # Simple map page that calls our own API
    path("", TemplateView.as_view(template_name="routing/map.html"), name="map"),
]
