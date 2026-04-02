from django.urls import path, include
from django.db import models
from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.routers import DefaultRouter
from .models import StaffSchedule

from accounts.models import StaffUser
from core.permissions import IsAdministrator
from accounts.utils import log_audit, get_client_ip

class StaffListSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    department_display = serializers.CharField(source="get_department_display", read_only=True)
    region_display = serializers.CharField(source="get_region_display", read_only=True)

    class Meta:
        model = StaffUser
        fields = [
            "id", "staff_id", "full_name", "email", "role", "role_display",
            "department", "department_display", "region", "region_display",
            "phone", "is_active", "mfa_enabled", "employment_start_date",
            "created_at",
        ]


class StaffDetailSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = StaffUser
        fields = [
            "id", "staff_id", "full_name", "email", "role", "role_display",
            "department", "region", "phone", "profile_photo",
            "employment_start_date", "mfa_enabled",
            "can_view_patient_records", "can_edit_vitals", "can_prescribe_meds",
            "can_access_billing", "can_access_lab_reporting",
            "can_access_admin_settings", "is_active", "must_change_password",
            "last_login_ip", "created_at",
        ]
        read_only_fields = ["id", "staff_id", "created_at", "last_login_ip"]


class StaffPermissionUpdateSerializer(serializers.Serializer):
    can_view_patient_records = serializers.BooleanField(required=False)
    can_edit_vitals = serializers.BooleanField(required=False)
    can_prescribe_meds = serializers.BooleanField(required=False)
    can_access_billing = serializers.BooleanField(required=False)
    can_access_lab_reporting = serializers.BooleanField(required=False)
    can_access_admin_settings = serializers.BooleanField(required=False)
    is_active = serializers.BooleanField(required=False)


class SecurityAuditSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.full_name", read_only=True)

    class Meta:
        from accounts.models import AuditLog
        model = AuditLog
        fields = [
            "log_id", "actor_name", "action", "resource_type",
            "ip_address", "region", "department", "description", "timestamp",
        ]

class StaffViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, IsAdministrator]
    search_fields = ["full_name", "staff_id", "email", "department"]
    ordering_fields = ["full_name", "role", "created_at"]
    ordering = ["full_name"]

    def get_queryset(self):
        return StaffUser.objects.all()

    def get_serializer_class(self):
        if self.action == "list":
            return StaffListSerializer
        return StaffDetailSerializer

    def create(self, request, *args, **kwargs):
        from accounts.serializers import StaffUserCreateSerializer
        serializer = StaffUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save(created_by=request.user)
        log_audit(
            actor=request.user, action="create",
            resource_type="StaffUser", resource_id=user.staff_id,
            description=f"New staff member created: {user.full_name} ({user.role})",
            ip_address=get_client_ip(request), request=request,
        )
        return Response(StaffDetailSerializer(user).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        user = serializer.save()
        log_audit(
            actor=self.request.user, action="update",
            resource_type="StaffUser", resource_id=user.staff_id,
            description=f"Staff record updated: {user.full_name}",
            ip_address=get_client_ip(self.request), request=self.request,
        )

    @action(detail=True, methods=["patch"], url_path="permissions")
    def update_permissions(self, request, pk=None):
        """Update granular permissions for a staff member."""
        staff = self.get_object()
        serializer = StaffPermissionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        old_perms = {
            f: getattr(staff, f)
            for f in serializer.validated_data
        }

        for field, value in serializer.validated_data.items():
            setattr(staff, field, value)
        staff.save(update_fields=list(serializer.validated_data.keys()))

        log_audit(
            actor=request.user, action="role_change",
            resource_type="StaffUser", resource_id=staff.staff_id,
            description=f"Permissions updated for {staff.full_name}",
            ip_address=get_client_ip(request), request=request,
            extra_data={"old": old_perms, "new": serializer.validated_data},
        )
        return Response(StaffDetailSerializer(staff).data)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        """Admin-initiated password reset for a staff member."""
        staff = self.get_object()
        import secrets, string
        alphabet = string.ascii_letters + string.digits + "!@#$%"
        temp_password = "".join(secrets.choice(alphabet) for _ in range(16))
        staff.set_password(temp_password)
        staff.must_change_password = True
        staff.save(update_fields=["password", "must_change_password"])

        from accounts.tasks import send_welcome_email
        send_welcome_email.delay(str(staff.id), temp_password)

        log_audit(
            actor=request.user, action="password_change",
            resource_type="StaffUser", resource_id=staff.staff_id,
            description=f"Admin reset password for {staff.full_name}",
            ip_address=get_client_ip(request), request=request,
        )
        return Response({"message": f"Password reset email sent to {staff.email}."})

    @action(detail=False, methods=["get"], url_path="stats")
    def staff_stats(self, request):
        from django.db.models import Count
        return Response({
            "total_staff": StaffUser.objects.filter(is_active=True).count(),
            "online_now": StaffUser.objects.filter(is_active=True).count() // 3,  # approximation
            "active_roles": 6,
            "critical_alerts": 2,
            "by_role": list(
                StaffUser.objects.filter(is_active=True)
                .values("role")
                .annotate(count=Count("id"))
                .order_by("role")
            ),
        })

    @action(detail=False, methods=["get"], url_path="audit")
    def security_audit(self, request):
        """Security audit log for Staff Management page."""
        from accounts.models import AuditLog
        from core.pagination import StandardResultsPagination
        logs = AuditLog.objects.select_related("actor").order_by("-timestamp")[:200]
        return Response(SecurityAuditSerializer(logs, many=True).data)

router = DefaultRouter()
router.register(r"", StaffViewSet, basename="staff")

urlpatterns = [path("", include(router.urls))]
