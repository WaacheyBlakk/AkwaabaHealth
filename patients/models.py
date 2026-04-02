import uuid
from django.db import models
from accounts.models import GHANA_REGIONS, StaffUser


GENDER_CHOICES = [("male", "Male"), ("female", "Female"), ("other", "Other")]
STATUS_CHOICES = [("active", "Active"), ("inactive", "Inactive"), ("deceased", "Deceased")]
BLOOD_GROUP_CHOICES = [
    ("A+", "A+"), ("A-", "A-"), ("B+", "B+"), ("B-", "B-"),
    ("AB+", "AB+"), ("AB-", "AB-"), ("O+", "O+"), ("O-", "O-"),
]
MARITAL_STATUS_CHOICES = [
    ("single", "Single"), ("married", "Married"),
    ("divorced", "Divorced"), ("widowed", "Widowed"),
]
ADMISSION_CHOICES = [
    ("outpatient", "Outpatient"), ("inpatient", "Inpatient"),
    ("emergency", "Emergency"),
]


class Patient(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient_id = models.CharField(max_length=20, unique=True, db_index=True,
                                  editable=False)  # e.g. P-10293

    # Core identity
    full_name = models.CharField(max_length=200, db_index=True)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES)
    blood_group = models.CharField(max_length=5, choices=BLOOD_GROUP_CHOICES,
                                   blank=True, null=True)
    marital_status = models.CharField(max_length=20, choices=MARITAL_STATUS_CHOICES,
                                      blank=True, null=True)
    religion = models.CharField(max_length=100, blank=True)
    occupation = models.CharField(max_length=100, blank=True)
    nationality = models.CharField(max_length=50, default="Ghanaian")

    # Contact
    phone = models.CharField(max_length=20, db_index=True)
    email = models.EmailField(blank=True, null=True)
    residential_address = models.TextField(blank=True)
    ghana_digital_address = models.CharField(max_length=20, blank=True,
                                             help_text="e.g. AK-044-9210")

    # Ghana-specific
    region = models.CharField(max_length=30, choices=GHANA_REGIONS, db_index=True)
    nhis_number = models.CharField(max_length=30, blank=True, null=True,
                                   unique=True, db_index=True)
    nhis_verified = models.BooleanField(default=False)
    nhis_expiry_date = models.DateField(blank=True, null=True)

    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active",
                               db_index=True)
    admission_type = models.CharField(max_length=20, choices=ADMISSION_CHOICES,
                                      default="outpatient")

    # Documents
    id_document = models.FileField(upload_to="patients/documents/", blank=True, null=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    registered_by = models.ForeignKey(
        StaffUser, null=True, on_delete=models.SET_NULL,
        related_name="registered_patients"
    )

    class Meta:
        db_table = "patients"
        ordering = ["full_name"]
        indexes = [
            models.Index(fields=["region", "status"]),
            models.Index(fields=["nhis_number"]),
            models.Index(fields=["full_name", "status"]),
        ]

    def __str__(self):
        return f"{self.patient_id} — {self.full_name}"

    @property
    def age(self):
        from django.utils import timezone
        today = timezone.now().date()
        dob = self.date_of_birth
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def save(self, *args, **kwargs):
        if not self.patient_id:
            last = Patient.objects.order_by("-created_at").first()
            if last and last.patient_id:
                try:
                    num = int(last.patient_id.split("-")[1]) + 1
                except (IndexError, ValueError):
                    num = 10001
            else:
                num = 10001
            self.patient_id = f"P-{num:05d}"
        super().save(*args, **kwargs)


class EmergencyContact(models.Model):
    patient = models.OneToOneField(
        Patient, on_delete=models.CASCADE, related_name="emergency_contact"
    )
    contact_name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=50, default="Spouse")
    phone = models.CharField(max_length=20)
    address = models.TextField(blank=True)

    class Meta:
        db_table = "patient_emergency_contacts"

    def __str__(self):
        return f"{self.contact_name} ({self.relationship}) — {self.patient.full_name}"


class PatientAllergy(models.Model):
    SEVERITY_CHOICES = [
        ("mild", "Mild"), ("moderate", "Moderate"),
        ("severe", "Severe"), ("anaphylaxis", "Anaphylaxis"),
    ]
    patient = models.ForeignKey(
        Patient, on_delete=models.CASCADE, related_name="allergies"
    )
    allergen = models.CharField(max_length=200)
    reaction = models.CharField(max_length=200, blank=True)
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES)
    is_critical = models.BooleanField(default=False)
    noted_at = models.DateTimeField(auto_now_add=True)
    noted_by = models.ForeignKey(StaffUser, null=True, on_delete=models.SET_NULL)

    class Meta:
        db_table = "patient_allergies"
        verbose_name_plural = "Patient Allergies"

    def __str__(self):
        return f"{self.allergen} ({self.severity}) — {self.patient.full_name}"


class PatientChronicCondition(models.Model):
    patient = models.ForeignKey(
        Patient, on_delete=models.CASCADE, related_name="chronic_conditions"
    )
    condition_name = models.CharField(max_length=200)
    icd10_code = models.CharField(max_length=20, blank=True)
    onset_date = models.DateField(blank=True, null=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(StaffUser, null=True, on_delete=models.SET_NULL)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "patient_chronic_conditions"

    def __str__(self):
        return f"{self.condition_name} — {self.patient.full_name}"
