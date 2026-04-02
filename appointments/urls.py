from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import AppointmentViewSet, DepartmentViewSet

router = DefaultRouter()
router.register(r"departments", DepartmentViewSet, basename="department")
router.register(r"", AppointmentViewSet, basename="appointment")

urlpatterns = [path("", include(router.urls))]
