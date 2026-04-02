from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework import serializers
from .models import StaffUser, AuditLog, SystemNotification

class StaffLoginSerializer(serializers.Serializer):
    staff_id = serializers.CharField(max_length=30)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    mfa_token = serializers.CharField(max_length=6, required=False, allow_blank=True)
    stay_logged_in = serializers.BooleanField(default=False)

    def validate_staff_id(self, value):
        return value.strip().upper()

    def validate_mfa_token(self, value):
        if value:
            value = value.strip()
            if not value.isdigit() or len(value) != 6:
                raise serializers.ValidationError("MFA token must be exactly 6 digits.")
        return value or None

class StaffUserSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    department_display = serializers.CharField(source="get_department_display", read_only=True)

    class Meta:
        model = StaffUser
        fields = [
            "id", "staff_id", "full_name", "email",
            "role", "role_display",
            "department", "department_display",
            "region", "phone",
            "profile_photo", "employment_start_date",
            "mfa_enabled",
            "can_view_patient_records", "can_edit_vitals",
            "can_prescribe_meds", "can_access_billing",
            "can_access_lab_reporting", "can_access_admin_settings",
            "is_active", "must_change_password",
            "created_at",
        ]
        read_only_fields = ["id", "staff_id", "created_at"]

class StaffUserCreateSerializer(serializers.ModelSerializer):

    class Meta:
        model = StaffUser
        fields = [
            "staff_id", "full_name", "email",
            "role", "department", "region",
            "phone", "employment_start_date",
            "can_view_patient_records", "can_edit_vitals",
            "can_prescribe_meds", "can_access_billing",
            "can_access_lab_reporting", "can_access_admin_settings",
        ]

    def create(self, validated_data):
        import secrets
        import string

        alphabet = string.ascii_letters + string.digits + "!@#$%"
        temp_password = "".join(secrets.choice(alphabet) for _ in range(16))

        staff_id = validated_data.pop("staff_id")
        email = validated_data.pop("email")

        user = StaffUser.objects.create_user(
            staff_id=staff_id,
            email=email,
            password=temp_password,
            **validated_data
        )

        user.must_change_password = True
        user.save()

        try:
            from accounts.tasks import send_welcome_email
            send_welcome_email.delay(str(user.id), temp_password)
        except ImportError:
            pass

        return user

class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        try:
            validate_password(value)
        except ValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value

    def validate(self, data):
        user = self.context["request"].user

        if not user.check_password(data["old_password"]):
            raise serializers.ValidationError({"old_password": "Incorrect password."})

        if data["new_password"] != data["confirm_password"]:
            raise serializers.ValidationError("Passwords do not match.")

        if data["old_password"] == data["new_password"]:
            raise serializers.ValidationError("New password must differ from old password.")

        return data

class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    uid = serializers.CharField()
    new_password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_new_password(self, value):
        try:
            validate_password(value)
        except ValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value

    def validate(self, data):
        if data["new_password"] != data["confirm_password"]:
            raise serializers.ValidationError("Passwords do not match.")

        if not data.get("token") or not data.get("uid"):
            raise serializers.ValidationError("Invalid reset credentials.")

        return data

class AuditLogSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    actor_staff_id = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = [
            "id", "log_id", "actor_name", "actor_staff_id",
            "action", "resource_type", "resource_id",
            "description", "ip_address",
            "region", "department",
            "patient_name", "timestamp",
        ]
        read_only_fields = fields

    def get_actor_name(self, obj):
        return obj.actor.full_name if obj.actor else "System"

    def get_actor_staff_id(self, obj):
        return obj.actor.staff_id if obj.actor else None

class SystemNotificationSerializer(serializers.ModelSerializer):

    class Meta:
        model = SystemNotification
        fields = [
            "id", "title", "message",
            "level", "is_active",
            "start_time", "end_time"
        ]
