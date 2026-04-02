import uuid
from django.db import models
from accounts.models import StaffUser
from patients.models import Patient
from appointments.models import Appointment

EHR_STATUS = [
    ("draft", "Draft"),
    ("final", "Final"),
    ("amended", "Amended"),
]

VISIT_TYPE = [
    ("outpatient", "Outpatient"),
    ("inpatient", "In-Patient"),
    ("emergency", "Emergency"),
    ("follow_up", "Follow-up"),
    ("telemedicine", "Telemedicine"),
]

MEDICATION_FREQUENCY = [
    ("once_daily", "Once Daily"),
    ("twice_daily", "Twice Daily"),
    ("three_times_daily", "Three Times Daily"),
    ("four_times_daily", "Four Times Daily"),
    ("every_8_hours", "Every 8 Hours"),
    ("every_8_hours_prn", "Every 8 Hours PRN"),
    ("every_12_hours", "Every 12 Hours"),
    ("as_needed", "As Needed (PRN)"),
    ("at_bedtime", "At Bedtime"),
    ("morning", "Once Daily (Morning)"),
    ("weekly", "Weekly"),
]


class EHRRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    record_id = models.CharField(max_length=30, unique=True, editable=False)

    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="ehr_records"
    )
    appointment = models.OneToOneField(
        Appointment, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="ehr_record"
    )
    attending_clinician = models.ForeignKey(
        StaffUser, on_delete=models.PROTECT, related_name="ehr_records",
        limit_choices_to={"role__in": ["doctor", "administrator"]}
    )
    visit_date = models.DateTimeField()
    visit_type = models.CharField(max_length=20, choices=VISIT_TYPE, default="outpatient")
    status = models.CharField(max_length=20, choices=EHR_STATUS, default="draft",
                              db_index=True)

    # ── Subjective (S) ──────────────────────────────────────────────────────
    chief_complaint = models.TextField()
    history_of_present_illness = models.TextField(blank=True)

    # ── Objective (O) ───────────────────────────────────────────────────────
    blood_pressure_systolic = models.PositiveSmallIntegerField(null=True, blank=True)
    blood_pressure_diastolic = models.PositiveSmallIntegerField(null=True, blank=True)
    heart_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    temperature_celsius = models.DecimalField(max_digits=4, decimal_places=1,
                                               null=True, blank=True)
    spo2_percent = models.PositiveSmallIntegerField(null=True, blank=True)
    respiratory_rate = models.PositiveSmallIntegerField(null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    height_cm = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    physical_exam_notes = models.TextField(blank=True)

    # ── Assessment (A) ──────────────────────────────────────────────────────
    primary_diagnosis = models.CharField(max_length=500, blank=True)
    primary_diagnosis_icd10 = models.CharField(max_length=20, blank=True)
    secondary_diagnoses = models.TextField(blank=True)
    clinical_impression = models.TextField(blank=True)

    # ── Plan (P) ────────────────────────────────────────────────────────────
    diagnostic_orders = models.TextField(blank=True)
    referrals = models.TextField(blank=True)
    patient_education = models.TextField(blank=True)
    follow_up_instructions = models.TextField(blank=True)

    # ── Signature ───────────────────────────────────────────────────────────
    is_signed = models.BooleanField(default=False)
    signed_at = models.DateTimeField(null=True, blank=True)
    digital_signature_hash = models.CharField(max_length=256, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "ehr_records"
        ordering = ["-visit_date"]
        indexes = [
            models.Index(fields=["patient", "visit_date"]),
            models.Index(fields=["attending_clinician", "visit_date"]),
            models.Index(fields=["status", "visit_date"]),
        ]

    def __str__(self):
        return f"{self.record_id} — {self.patient.full_name} ({self.visit_date.date()})"

    @property
    def bp_display(self):
        if self.blood_pressure_systolic and self.blood_pressure_diastolic:
            return f"{self.blood_pressure_systolic}/{self.blood_pressure_diastolic}"
        return None

    @property
    def is_hypertensive(self):
        if self.blood_pressure_systolic:
            return self.blood_pressure_systolic >= 140 or self.blood_pressure_diastolic >= 90
        return False

    def save(self, *args, **kwargs):
        if not self.record_id:
            count = EHRRecord.objects.count() + 1
            year = self.visit_date.year if self.visit_date else 2026
            self.record_id = f"EHR-{year}-{count:05d}"
        # Prevent modification of signed final records
        if self.pk and self.is_signed and self.status == "final":
            original = EHRRecord.objects.get(pk=self.pk)
            if original.is_signed:
                raise ValueError("Signed EHR records cannot be modified. Create an amended record.")
        super().save(*args, **kwargs)


class Prescription(models.Model):
    """Medications prescribed within an EHR visit."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ehr_record = models.ForeignKey(
        EHRRecord, on_delete=models.CASCADE, related_name="prescriptions"
    )
    medication_name = models.CharField(max_length=200)
    dosage = models.CharField(max_length=100)
    frequency = models.CharField(max_length=50, choices=MEDICATION_FREQUENCY)
    duration_days = models.PositiveSmallIntegerField()
    quantity = models.PositiveSmallIntegerField(default=1)
    route = models.CharField(max_length=50, default="Oral",
                             help_text="e.g. Oral, IV, IM, Topical")
    special_instructions = models.TextField(blank=True)
    is_nhis_covered = models.BooleanField(default=False)
    prescribed_by = models.ForeignKey(
        StaffUser, on_delete=models.PROTECT, related_name="prescriptions",
        limit_choices_to={"can_prescribe_meds": True}
    )
    prescribed_at = models.DateTimeField(auto_now_add=True)
    dispensed = models.BooleanField(default=False)
    dispensed_at = models.DateTimeField(null=True, blank=True)
    dispensed_by = models.ForeignKey(
        StaffUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="dispensed_prescriptions"
    )

    class Meta:
        db_table = "prescriptions"
        ordering = ["prescribed_at"]

    def __str__(self):
        return f"{self.medication_name} {self.dosage} — {self.ehr_record.patient.full_name}"
