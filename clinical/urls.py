from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import EHRViewSet

router = DefaultRouter()
router.register(r"ehr", EHRViewSet, basename="ehr")

urlpatterns = [path("", include(router.urls))]
