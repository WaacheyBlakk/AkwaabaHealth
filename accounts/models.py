import uuid
import pyotp
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models, transaction
from django.utils import timezone
from django.core.exceptions import ValidationError


GHANA_REGIONS = [
    ("greater_accra", "Greater Accra"),
    ("ashanti", "Ashanti"),
    ("western", "Western"),
    ("central", "Central"),
    ("eastern", "Eastern"),
    ("northern", "Northern"),
    ("upper_east", "Upper East"),
    ("upper_west", "Upper West"),
    ("volta", "Volta"),
    ("bono", "Bono"),
    ("bono_east", "Bono East"),
    ("oti", "Oti"),
    ("ahafo", "Ahafo"),
    ("western_north", "Western North"),
    ("savannah", "Savannah"),
    ("north_east", "North East"),
]

ROLE_CHOICES = [
    ("administrator", "Administrator"),
    ("doctor", "Doctor"),
    ("nurse", "Nurse"),
    ("receptionist", "Receptionist"),
    ("lab_technician", "Lab Technician"),
    ("pharmacist", "Pharmacist"),
]

DEPARTMENT_CHOICES = [
    ("general_outpatient", "General Outpatient"),
    ("cardiology", "Cardiology"),
    ("pediatrics", "Pediatrics"),
    ("maternity", "Maternity"),
    ("laboratory", "Laboratory"),
    ("emergency", "Emergency"),
    ("inpatient_care", "Inpatient Care"),
    ("pharmacy", "Pharmacy"),
    ("radiology", "Radiology"),
    ("orthopedics", "Orthopedics"),
    ("general_medicine", "General Medicine"),
    ("administration", "Administration"),
]

class StaffUserManager(BaseUserManager):

    def create_user(self, staff_id, email, password=None, **extra_fields):
        if not staff_id:
            raise ValueError("Staff ID is required.")
        if not email:
            raise ValueError("Email is required.")
        if not extra_fields.get("full_name"):
            raise ValueError("Full name is required.")

        email = self.normalize_email(email)

        user = self.model(
            staff_id=staff_id,
            email=email,
            **extra_fields
        )

        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, staff_id, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", "administrator")
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self.create_user(staff_id, email, password, **extra_fields)

class StaffUser(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    staff_id = models.CharField(
        max_length=30,
        unique=True,
        db_index=True,
        help_text="e.g. STF-2024-045 or K.MENSAH"
    )
    email = models.EmailField(unique=True, db_index=True)
    full_name = models.CharField(max_length=200)

    role = models.CharField(max_length=30, choices=ROLE_CHOICES, default="nurse")
    department = models.CharField(max_length=50, choices=DEPARTMENT_CHOICES, blank=True, null=True)

    region = models.CharField(max_length=30, choices=GHANA_REGIONS, default="greater_accra")
    phone = models.CharField(max_length=20, blank=True)

    profile_photo = models.ImageField(upload_to="staff/photos/", blank=True, null=True)

    employment_start_date = models.DateField(blank=True, null=True)

    # Permissions
    can_view_patient_records = models.BooleanField(default=True)
    can_edit_vitals = models.BooleanField(default=False)
    can_prescribe_meds = models.BooleanField(default=False)
    can_access_billing = models.BooleanField(default=False)
    can_access_lab_reporting = models.BooleanField(default=False)
    can_access_admin_settings = models.BooleanField(default=False)

    # MFA
    mfa_enabled = models.BooleanField(default=True)
    mfa_secret = models.CharField(max_length=64, blank=True)
    mfa_verified_at = models.DateTimeField(blank=True, null=True)

    # Security
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=True)

    last_login_ip = models.GenericIPAddressField(blank=True, null=True)
    failed_login_attempts = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(blank=True, null=True)

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    created_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_staff"
    )

    objects = StaffUserManager()

    USERNAME_FIELD = "staff_id"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["email", "full_name"]

    class Meta:
        db_table = "staff_users"
        verbose_name = "Staff Member"
        verbose_name_plural = "Staff Members"
        ordering = ["full_name"]
        indexes = [
            models.Index(fields=["role", "department"]),
            models.Index(fields=["role", "is_active"]),
        ]

    def __str__(self):
        return f"{self.full_name} ({self.staff_id}) — {self.get_role_display()}"

    @property
    def is_locked(self):
        return bool(self.locked_until and timezone.now() < self.locked_until)

    def generate_mfa_secret(self):
        self.mfa_secret = pyotp.random_base32()
        self.save(update_fields=["mfa_secret"])

    def get_mfa_totp(self):
        if not self.mfa_secret:
            raise ValueError("MFA secret not initialized.")
        return pyotp.TOTP(self.mfa_secret)

    def verify_mfa_token(self, token: str) -> bool:
        if not token or not token.isdigit():
            return False
        totp = self.get_mfa_totp()
        return totp.verify(token, valid_window=1)

    def apply_role_permissions(self):
        role_map = {
            "administrator": dict(
                can_view_patient_records=True,
                can_edit_vitals=True,
                can_prescribe_meds=False,
                can_access_billing=True,
                can_access_lab_reporting=True,
                can_access_admin_settings=True,
                is_staff=True,
            ),
            "doctor": dict(
                can_view_patient_records=True,
                can_edit_vitals=True,
                can_prescribe_meds=True,
                can_access_lab_reporting=True,
            ),
            "nurse": dict(
                can_view_patient_records=True,
                can_edit_vitals=True,
            ),
            "receptionist": dict(
                can_view_patient_records=True,
                can_access_billing=True,
            ),
            "lab_technician": dict(
                can_view_patient_records=True,
                can_access_lab_reporting=True,
            ),
            "pharmacist": dict(
                can_view_patient_records=True,
                can_prescribe_meds=True,
            ),
        }

        perms = role_map.get(self.role, {})
        for field, value in perms.items():
            setattr(self, field, value)

    def save(self, *args, **kwargs):
        self.apply_role_permissions()
        super().save(*args, **kwargs)

class AuditLog(models.Model):

    ACTION_CHOICES = [
        ("login", "Login"),
        ("logout", "Logout"),
        ("login_failed", "Login Failed"),
        ("view", "View Record"),
        ("create", "Create Record"),
        ("update", "Update Record"),
        ("delete", "Delete Record"),
        ("export", "Export Data"),
        ("password_change", "Password Change"),
        ("mfa_verify", "MFA Verified"),
        ("role_change", "Role Changed"),
        ("prescription", "Prescription Written"),
        ("lab_result", "Lab Result Recorded"),
        ("billing", "Billing Action"),
        ("nhis_claim", "NHIS Claim Submitted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    log_id = models.CharField(max_length=20, unique=True, editable=False)

    actor = models.ForeignKey(
        StaffUser,
        null=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs"
    )

    action = models.CharField(max_length=30, choices=ACTION_CHOICES)

    resource_type = models.CharField(max_length=50, blank=True)
    resource_id = models.CharField(max_length=100, blank=True)

    description = models.TextField(blank=True)

    ip_address = models.GenericIPAddressField(blank=True, null=True)
    user_agent = models.TextField(blank=True)

    region = models.CharField(max_length=30, choices=GHANA_REGIONS, blank=True)
    department = models.CharField(max_length=50, blank=True, null=True)

    extra_data = models.JSONField(default=dict, blank=True)

    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    patient_id = models.CharField(max_length=50, blank=True)
    patient_name = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "audit_logs"
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["actor", "timestamp"]),
            models.Index(fields=["action", "timestamp"]),
            models.Index(fields=["patient_id", "timestamp"]),
        ]

    def __str__(self):
        actor = self.actor.full_name if self.actor else "System"
        return f"[{self.log_id}] {actor} — {self.action} @ {self.timestamp}"

    def save(self, *args, **kwargs):
        if not self.log_id:
            self.log_id = f"AH-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

class SystemNotification(models.Model):

    LEVEL_CHOICES = [
        ("info", "Info"),
        ("warning", "Warning"),
        ("critical", "Critical"),
    ]

    title = models.CharField(max_length=200)
    message = models.TextField()

    level = models.CharField(max_length=20, choices=LEVEL_CHOICES, default="info")

    is_active = models.BooleanField(default=True)

    start_time = models.DateTimeField(blank=True, null=True)
    end_time = models.DateTimeField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "system_notifications"
        ordering = ["-created_at"]

    def clean(self):
        if self.start_time and self.end_time and self.start_time > self.end_time:
            raise ValidationError("Start time must be before end time.")

    def __str__(self):
        return f"[{self.level.upper()}] {self.title}"
