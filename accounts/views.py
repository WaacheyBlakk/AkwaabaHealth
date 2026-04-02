"""
accounts/views.py
Authentication views with MFA, brute-force protection, and HIPAA audit logging.
"""
import logging
from django.contrib.auth import authenticate
from django.db import models
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from rest_framework import status, generics
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError

from .models import StaffUser, AuditLog, SystemNotification
from .serializers import (
    StaffLoginSerializer,
    StaffUserSerializer,
    PasswordChangeSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
    SystemNotificationSerializer,
    AuditLogSerializer,
)
from .utils import get_client_ip, log_audit, send_password_reset_email

security_logger = logging.getLogger("akwaaba.security")
audit_logger = logging.getLogger("akwaaba.audit")


class LoginRateThrottle(AnonRateThrottle):
    rate = "5/minute"
    scope = "login"


class StaffLoginView(APIView):
    """
    Step 1 of auth: Staff ID + Password → returns MFA challenge or tokens.
    MFA token can be sent in the same request for single-step login.
    """
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        serializer = StaffLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        staff_id = serializer.validated_data["staff_id"]
        password = serializer.validated_data["password"]
        mfa_token = serializer.validated_data.get("mfa_token", "")
        stay_logged_in = serializer.validated_data.get("stay_logged_in", False)
        ip = get_client_ip(request)

        # Authenticate credentials
        user = authenticate(request, username=staff_id, password=password)

        if user is None:
            self._handle_failed_login(staff_id, ip, request)
            return Response(
                {"error": True, "message": "Invalid credentials."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        if not user.is_active:
            return Response(
                {"error": True, "message": "Account is inactive. Contact IT support."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if user.is_locked:
            return Response(
                {"error": True, "message": "Account temporarily locked. Try again later."},
                status=status.HTTP_423_LOCKED,
            )

        # MFA verification
        if user.mfa_enabled:
            if not mfa_token:
                # Return a challenge — frontend should re-submit with token
                return Response(
                    {"mfa_required": True, "message": "Enter your 6-digit MFA token."},
                    status=status.HTTP_200_OK,
                )
            if not user.verify_mfa_token(mfa_token):
                security_logger.warning("Invalid MFA token | user=%s | ip=%s", staff_id, ip)
                log_audit(
                    actor=user, action="login_failed",
                    description=f"Invalid MFA token from {ip}",
                    ip_address=ip, request=request,
                )
                return Response(
                    {"error": True, "message": "Invalid MFA token."},
                    status=status.HTTP_401_UNAUTHORIZED,
                )

        # Issue JWT tokens
        refresh = RefreshToken.for_user(user)
        access = refresh.access_token

        # Update last login metadata
        user.last_login_ip = ip
        user.failed_login_attempts = 0
        user.locked_until = None
        user.mfa_verified_at = timezone.now()
        user.save(update_fields=[
            "last_login_ip", "failed_login_attempts",
            "locked_until", "mfa_verified_at"
        ])

        # Mark session as MFA-verified
        request.session["mfa_verified"] = True
        request.session["user_id"] = str(user.id)

        if stay_logged_in:
            request.session.set_expiry(86400 * 1)  # 24 hours for shift

        log_audit(
            actor=user, action="login",
            description=f"Successful login from {ip}",
            ip_address=ip, request=request,
        )

        return Response({
            "access": str(access),
            "refresh": str(refresh),
            "user": StaffUserSerializer(user).data,
            "must_change_password": user.must_change_password,
            "mfa_verified": True,
        }, status=status.HTTP_200_OK)

    def _handle_failed_login(self, staff_id, ip, request):
        security_logger.warning("Failed login | staff_id=%s | ip=%s", staff_id, ip)
        try:
            user = StaffUser.objects.get(staff_id=staff_id)
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 5:
                user.locked_until = timezone.now() + timezone.timedelta(hours=1)
            user.save(update_fields=["failed_login_attempts", "locked_until"])
            log_audit(
                actor=user, action="login_failed",
                description=f"Failed login attempt #{user.failed_login_attempts} from {ip}",
                ip_address=ip, request=request,
            )
        except StaffUser.DoesNotExist:
            log_audit(
                actor=None, action="login_failed",
                description=f"Login attempt with unknown staff_id: {staff_id} from {ip}",
                ip_address=ip, request=request,
            )


class MFAVerifyView(APIView):
    """Stand-alone MFA verification (for when token was not included in login step)."""
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        staff_id = request.data.get("staff_id", "").upper()
        token = request.data.get("mfa_token", "").strip()
        ip = get_client_ip(request)

        try:
            user = StaffUser.objects.get(staff_id=staff_id)
        except StaffUser.DoesNotExist:
            return Response({"error": True, "message": "User not found."},
                            status=status.HTTP_404_NOT_FOUND)

        if not user.verify_mfa_token(token):
            return Response({"error": True, "message": "Invalid MFA token."},
                            status=status.HTTP_401_UNAUTHORIZED)

        request.session["mfa_verified"] = True
        log_audit(actor=user, action="mfa_verify",
                  description="MFA token verified", ip_address=ip, request=request)

        return Response({"mfa_verified": True}, status=status.HTTP_200_OK)


class StaffLogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        try:
            refresh_token = request.data.get("refresh")
            if refresh_token:
                token = RefreshToken(refresh_token)
                token.blacklist()
        except TokenError:
            pass

        log_audit(
            actor=request.user, action="logout",
            description="User logged out",
            ip_address=get_client_ip(request),
            request=request,
        )

        request.session.flush()
        return Response({"message": "Logged out successfully."}, status=status.HTTP_200_OK)


class PasswordChangeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user
        if not user.check_password(serializer.validated_data["old_password"]):
            return Response(
                {"error": True, "message": "Old password is incorrect."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(serializer.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])

        log_audit(
            actor=user, action="password_change",
            description="Password changed",
            ip_address=get_client_ip(request),
            request=request,
        )

        return Response({"message": "Password changed successfully."})


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        # Always return 200 to prevent email enumeration
        try:
            user = StaffUser.objects.get(email=email, is_active=True)
            send_password_reset_email(user, request)
        except StaffUser.DoesNotExist:
            pass

        return Response({"message": "If that email exists, a reset link has been sent."})


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            uid = force_str(urlsafe_base64_decode(serializer.validated_data["uid"]))
            user = StaffUser.objects.get(pk=uid)
        except (StaffUser.DoesNotExist, ValueError, TypeError):
            return Response({"error": True, "message": "Invalid reset link."},
                            status=status.HTTP_400_BAD_REQUEST)

        if not default_token_generator.check_token(user, serializer.validated_data["token"]):
            return Response({"error": True, "message": "Reset link is invalid or expired."},
                            status=status.HTTP_400_BAD_REQUEST)

        user.set_password(serializer.validated_data["new_password"])
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])

        log_audit(actor=user, action="password_change",
                  description="Password reset via email link",
                  ip_address=get_client_ip(request), request=request)

        return Response({"message": "Password reset successful. You may now log in."})


class DashboardView(APIView):
    """Main dashboard stats — cached for 60 seconds."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.core.cache import cache
        cache_key = "dashboard_stats"
        data = cache.get(cache_key)

        if not data:
            data = self._build_dashboard_data()
            cache.set(cache_key, data, 60)

        return Response(data)

    def _build_dashboard_data(self):
        from django.utils import timezone
        from patients.models import Patient
        from appointments.models import Appointment
        from billing.models import Invoice
        from laboratory.models import LabOrder
        from staff.models import StaffSchedule

        today = timezone.now().date()
        this_month_start = today.replace(day=1)

        total_patients = Patient.objects.count()
        patients_last_month = Patient.objects.filter(
            created_at__date__lt=this_month_start
        ).count()
        patient_growth = round(
            ((total_patients - patients_last_month) / max(patients_last_month, 1)) * 100, 1
        )

        today_appointments = Appointment.objects.filter(appointment_date=today)
        confirmed_today = today_appointments.filter(status="confirmed").count()
        total_today = today_appointments.count()
        slots_remaining = max(0, 56 - total_today)  # 56 total daily slots

        monthly_revenue = Invoice.objects.filter(
            created_at__date__gte=this_month_start,
            payment_status="paid",
        ).aggregate(total=models.Sum("total_payable"))["total"] or 0

        lab_pending = LabOrder.objects.filter(status__in=["pending", "processing"]).count()
        lab_urgent = LabOrder.objects.filter(urgency="urgent", status__in=["pending"]).count()
        lab_abnormal = LabOrder.objects.filter(is_abnormal=True, status="completed").count()

        # Staff overview
        from accounts.models import StaffUser
        doctors_total = StaffUser.objects.filter(role="doctor", is_active=True).count()
        nurses_total = StaffUser.objects.filter(role="nurse", is_active=True).count()
        lab_tech_total = StaffUser.objects.filter(role="lab_technician", is_active=True).count()

        # Monthly revenue chart (last 6 months)
        revenue_chart = self._get_monthly_revenue()

        # Recent activity
        from accounts.models import AuditLog
        recent_logs = AuditLog.objects.select_related("actor").order_by("-timestamp")[:10]
        from accounts.serializers import AuditLogSerializer
        logs_data = AuditLogSerializer(recent_logs, many=True).data

        return {
            "total_patients": total_patients,
            "patient_growth_percent": patient_growth,
            "appointments_today": total_today,
            "confirmed_today": confirmed_today,
            "slots_remaining": slots_remaining,
            "revenue_this_month_ghs": float(monthly_revenue),
            "lab_tests_pending": lab_pending,
            "lab_urgent_cases": lab_urgent,
            "lab_abnormal": lab_abnormal,
            "staffing": {
                "doctors": {"total": doctors_total, "on_duty": min(doctors_total, 18)},
                "nurses": {"total": nurses_total, "on_duty": min(nurses_total, 42)},
                "lab_technicians": {"total": lab_tech_total, "on_duty": min(lab_tech_total, 8)},
            },
            "revenue_chart": revenue_chart,
            "recent_activity": logs_data,
            "system_status": "online",
            "ghs_server": "active",
        }

    def _get_monthly_revenue(self):
        from django.db.models import Sum
        from django.db.models.functions import TruncMonth
        from billing.models import Invoice
        from django.utils import timezone

        six_months_ago = timezone.now() - timezone.timedelta(days=180)
        results = (
            Invoice.objects.filter(
                payment_status="paid",
                created_at__gte=six_months_ago
            )
            .annotate(month=TruncMonth("created_at"))
            .values("month")
            .annotate(revenue=Sum("total_payable"))
            .order_by("month")
        )
        return [
            {"month": r["month"].strftime("%b"), "revenue": float(r["revenue"] or 0)}
            for r in results
        ]

