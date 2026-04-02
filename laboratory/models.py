import uuid
from django.db import models
from accounts.models import StaffUser
from patients.models import Patient

LAB_STATUS = [
    ("pending", "Pending"),
    ("sample_collected", "Sample Collected"),
    ("processing", "Processing"),
    ("completed", "Completed"),
    ("cancelled", "Cancelled"),
]

URGENCY_CHOICES = [
    ("routine", "Routine"),
    ("urgent", "Urgent"),
    ("stat", "STAT"),
]

SAMPLE_TYPE = [
    ("blood_whole", "Blood (Whole/Serum)"),
    ("blood_edta", "Blood (EDTA)"),
    ("urine", "Urine"),
    ("stool", "Stool"),
    ("swab", "Swab"),
    ("sputum", "Sputum"),
    ("csf", "CSF"),
    ("other", "Other"),
]

COLLECTION_LOCATION = [
    ("opd", "Out-Patient Department (OPD)"),
    ("ward_a", "Ward A"),
    ("ward_b", "Ward B"),
    ("icu", "ICU"),
    ("maternity", "Maternity"),
    ("emergency", "Emergency"),
]


class LabTest(models.Model):
    """Master catalogue of available laboratory tests."""
    name = models.CharField(max_length=200, unique=True)
    short_code = models.CharField(max_length=20, unique=True)
    category = models.CharField(max_length=100)
    default_sample_type = models.CharField(max_length=30, choices=SAMPLE_TYPE,
                                            default="blood_whole")
    normal_range_text = models.CharField(max_length=200, blank=True)
    unit = models.CharField(max_length=50, blank=True)
    price_ghs = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    nhis_covered = models.BooleanField(default=False)
    turnaround_hours = models.PositiveSmallIntegerField(default=4)
    is_active = models.BooleanField(default=True)
    instructions = models.TextField(blank=True)

    class Meta:
        db_table = "lab_tests"
        ordering = ["category", "name"]

    def __str__(self):
        return f"{self.name} ({self.short_code})"


class LabOrder(models.Model):
    """A lab requisition (may contain multiple tests)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_id = models.CharField(max_length=30, unique=True, editable=False, db_index=True)

    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="lab_orders"
    )
    requesting_clinician = models.ForeignKey(
        StaffUser, on_delete=models.PROTECT, related_name="lab_orders_requested",
        limit_choices_to={"role__in": ["doctor", "administrator"]}
    )
    assigned_technician = models.ForeignKey(
        StaffUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="lab_orders_assigned",
        limit_choices_to={"role__in": ["lab_technician", "administrator"]}
    )

    urgency = models.CharField(max_length=20, choices=URGENCY_CHOICES, default="routine",
                                db_index=True)
    status = models.CharField(max_length=30, choices=LAB_STATUS, default="pending",
                               db_index=True)
    collection_location = models.CharField(max_length=50, choices=COLLECTION_LOCATION,
                                            default="opd")
    clinical_justification = models.TextField(blank=True)
    nhis_auth_number = models.CharField(max_length=50, blank=True)
    use_nhis = models.BooleanField(default=False)

    preferred_collection_date = models.DateField(null=True, blank=True)
    preferred_collection_time = models.TimeField(null=True, blank=True)
    sample_collected_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    is_abnormal = models.BooleanField(default=False, db_index=True)
    critical_result_notified = models.BooleanField(default=False)
    critical_result_notified_at = models.DateTimeField(null=True, blank=True)

    pathologist_signature = models.CharField(max_length=256, blank=True)
    pathologist_signed_at = models.DateTimeField(null=True, blank=True)
    pathologist = models.ForeignKey(
        StaffUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="signed_lab_orders"
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "lab_orders"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "urgency"]),
            models.Index(fields=["patient", "created_at"]),
            models.Index(fields=["is_abnormal", "critical_result_notified"]),
        ]

    def __str__(self):
        return f"{self.order_id} — {self.patient.full_name} [{self.status}]"

    def save(self, *args, **kwargs):
        if not self.order_id:
            from django.utils import timezone
            year = timezone.now().year
            count = LabOrder.objects.count() + 1
            self.order_id = f"LAB-{year}-{count:04d}"
        super().save(*args, **kwargs)


class LabOrderItem(models.Model):
    """Individual test within a lab order."""
    lab_order = models.ForeignKey(
        LabOrder, on_delete=models.CASCADE, related_name="items"
    )
    test = models.ForeignKey(LabTest, on_delete=models.PROTECT)
    sample_type = models.CharField(max_length=30, choices=SAMPLE_TYPE)
    urgency = models.CharField(max_length=20, choices=URGENCY_CHOICES, default="routine")
    status = models.CharField(max_length=30, choices=LAB_STATUS, default="pending")

    # Results
    result_value = models.CharField(max_length=500, blank=True)
    result_unit = models.CharField(max_length=50, blank=True)
    reference_range = models.CharField(max_length=200, blank=True)
    result_flag = models.CharField(
        max_length=20, blank=True,
        help_text="H=High, L=Low, HH=Critical High, LL=Critical Low, +=Positive, -=Negative"
    )
    is_abnormal = models.BooleanField(default=False)
    result_notes = models.TextField(blank=True)
    result_recorded_at = models.DateTimeField(null=True, blank=True)
    result_recorded_by = models.ForeignKey(
        StaffUser, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="recorded_results"
    )

    class Meta:
        db_table = "lab_order_items"

    def __str__(self):
        return f"{self.test.name} — {self.lab_order.order_id}"
