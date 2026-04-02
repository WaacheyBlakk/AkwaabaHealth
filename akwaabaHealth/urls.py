"""
URL configuration for akwaabaHealth project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework_simplejwt.views import TokenRefreshView

from accounts.views import (
    StaffLoginView, StaffLogoutView, MFAVerifyView,
    PasswordChangeView, PasswordResetRequestView, PasswordResetConfirmView,
)

urlpatterns = [
    # Django admin
    path("admin/", admin.site.urls),

    # Auth
    path("api/v1/auth/login/", StaffLoginView.as_view(), name="login"),
    path("api/v1/auth/logout/", StaffLogoutView.as_view(), name="logout"),
    path("api/v1/auth/mfa/verify/", MFAVerifyView.as_view(), name="mfa-verify"),
    path("api/v1/auth/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("api/v1/auth/password/change/", PasswordChangeView.as_view(), name="password-change"),
    path("api/v1/auth/password/reset/", PasswordResetRequestView.as_view(), name="password-reset"),
    path("api/v1/auth/password/reset/confirm/", PasswordResetConfirmView.as_view(), name="password-reset-confirm"),

    # Dashboard
    path("api/v1/dashboard/", include("accounts.urls.dashboard")),

    # Core modules
    path("api/v1/patients/", include("patients.urls")),
    path("api/v1/appointments/", include("appointments.urls")),
    path("api/v1/clinical/", include("clinical.urls")),
    path("api/v1/billing/", include("billing.urls")),
    path("api/v1/laboratory/", include("laboratory.urls")),
    path("api/v1/staff/", include("staff.urls")),

    # Health check
    path("api/v1/health/", include("core.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

