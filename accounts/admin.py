from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import StaffUser, AuditLog, SystemNotification

@admin.register(StaffUser)
class StaffUserAdmin(UserAdmin):

    list_display = [
        "staff_id", "full_name", "email", "role", "department",
        "region", "is_active", "mfa_enabled", "created_at"
    ]

    list_filter = ["role", "department", "region", "is_active"]

    search_fields = ["staff_id", "full_name", "email"]

    ordering = ["full_name"]

    readonly_fields = [
        "id", "created_at", "updated_at",
        "last_login_ip", "mfa_secret",
        "failed_login_attempts", "locked_until"
    ]

    filter_horizontal = ("groups", "user_permissions")

    fieldsets = (
        ("Identity", {
            "fields": ("id", "staff_id", "full_name", "email", "phone", "profile_photo")
        }),
        ("Authentication", {
            "fields": ("password",)
        }),
        ("Role & Dept", {
            "fields": ("role", "department", "region", "employment_start_date")
        }),
        ("Permissions", {
            "classes": ("collapse",),
            "fields": (
                "can_view_patient_records", "can_edit_vitals", "can_prescribe_meds",
                "can_access_billing", "can_access_lab_reporting",
                "can_access_admin_settings",
                "is_active", "is_staff", "is_superuser",
                "groups", "user_permissions"
            )
        }),
        ("MFA & Security", {
            "classes": ("collapse",),
            "fields": (
                "mfa_enabled", "mfa_verified_at", "must_change_password",
                "last_login_ip", "failed_login_attempts", "locked_until",
            )
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": (
                "staff_id", "full_name", "email",
                "password1", "password2",
                "role", "department", "region",
            ),
        }),
    )

@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):

    list_display = [
        "log_id", "actor", "action", "resource_type",
        "patient_name", "ip_address", "timestamp"
    ]

    list_filter = ["action", "resource_type"]

    search_fields = [
        "log_id", "actor__full_name",
        "patient_name", "description"
    ]

    readonly_fields = [f.name for f in AuditLog._meta.concrete_fields]

    ordering = ["-timestamp"]

    autocomplete_fields = ["actor"]

    date_hierarchy = "timestamp"

    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(SystemNotification)
class SystemNotificationAdmin(admin.ModelAdmin):

    list_display = ["title", "level", "is_active", "start_time", "end_time"]

    list_filter = ["level", "is_active", "start_time"]

    search_fields = ["title", "message"]

    ordering = ["-created_at"]
