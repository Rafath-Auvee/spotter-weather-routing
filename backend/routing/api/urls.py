from django.urls import re_path

from routing.api import views

urlpatterns = [
    re_path(r"^health/?$", views.health_check, name="health"),
    re_path(r"^geocode/?$", views.geocode_view, name="geocode"),
    re_path(r"^routes/analyze/?$", views.analyze_routes_view, name="analyze-routes"),
]
