import uuid
from django.db import models
from accounts.models import StaffUser, DEPARTMENT_CHOICES
from patients.models import Patient

APPOINTMENT_STATUS = [
    ("pending", "Pending Confirmation"),
    ("confirmed", "Confirmed"),
    ("completed", "Completed"),
    ("cancelled", "Cancelled"),
    ("rescheduled", "Rescheduled"),
    ("no_show", "No Show"),
]

APPOINTMENT_TYPE = [
    ("in_person", "In-person Consultation"),
    ("follow_up", "Follow-up Visit"),
    ("emergency", "Emergency"),
    ("routine_checkup", "Routine Checkup"),
    ("specialist_referral", "Specialist Referral"),
    ("lab_collection", "Lab Collection"),
]


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    daily_slot_limit = models.PositiveSmallIntegerField(default=20)
    head_of_department = models.ForeignKey(
        StaffUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="headed_departments"
    )

    class Meta:
        db_table = "departments"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Appointment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment_id = models.CharField(max_length=20, unique=True, editable=False, db_index=True)

    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="appointments"
    )
    doctor = models.ForeignKey(
        StaffUser, on_delete=models.PROTECT, related_name="appointments",
        limit_choices_to={"role": "doctor"}
    )
    department = models.ForeignKey(
        Department, on_delete=models.PROTECT, related_name="appointments",
        null=True, blank=True
    )

    appointment_date = models.DateField(db_index=True)
    appointment_time = models.TimeField()
    appointment_type = models.CharField(max_length=30, choices=APPOINTMENT_TYPE,
                                        default="in_person")
    status = models.CharField(max_length=20, choices=APPOINTMENT_STATUS,
                               default="pending", db_index=True)

    use_nhis = models.BooleanField(default=False)
    payment_required = models.BooleanField(default=True)
    reason_for_visit = models.TextField(blank=True)
    clinical_notes = models.TextField(blank=True)

    # Rescheduling
    rescheduled_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="rescheduled_to"
    )
    cancellation_reason = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        StaffUser, null=True, on_delete=models.SET_NULL,
        related_name="created_appointments"
    )

    class Meta:
        db_table = "appointments"
        ordering = ["appointment_date", "appointment_time"]
        indexes = [
            models.Index(fields=["appointment_date", "status"]),
            models.Index(fields=["doctor", "appointment_date"]),
            models.Index(fields=["patient", "appointment_date"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "appointment_time"],
                name="unique_doctor_slot",
                condition=models.Q(status__in=["pending", "confirmed"]),
            )
        ]

    def __str__(self):
        return f"{self.appointment_id} — {self.patient.full_name} @ {self.appointment_date} {self.appointment_time}"

    def save(self, *args, **kwargs):
        if not self.appointment_id:
            from django.utils import timezone
            year = timezone.now().year
            count = Appointment.objects.count() + 42
            self.appointment_id = f"APT-{year}-{count:04d}"
        super().save(*args, **kwargs)
