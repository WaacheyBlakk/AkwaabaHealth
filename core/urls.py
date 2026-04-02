from django.urls import path
from .views import HealthCheckView, SystemStatusView

urlpatterns = [
    path("", HealthCheckView.as_view(), name="health-check"),
    path("system-status/", SystemStatusView.as_view(), name="system-status"),
]
