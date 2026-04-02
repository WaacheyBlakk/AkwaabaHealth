"""
billing/models.py
Billing, NHIS claims, and revenue management matching the HMS billing screens.
"""
import uuid
from decimal import Decimal
from django.db import models
from accounts.models import StaffUser
from patients.models import Patient

PAYMENT_STATUS = [
    ("draft", "Draft"),
    ("pending", "Pending"),
    ("paid", "Paid"),
    ("overdue", "Overdue"),
    ("cancelled", "Cancelled"),
    ("refunded", "Refunded"),
]

NHIS_COVERAGE_STATUS = [
    ("not_covered", "Self Pay / N/A"),
    ("partial", "Partial Coverage"),
    ("full", "Fully Covered"),
]

PAYMENT_METHOD = [
    ("cash", "Cash"),
    ("mobile_money", "Mobile Money (MoMo)"),
    ("nhis_claim", "NHIS Claim"),
    ("private_insurance", "Private Insurance"),
    ("bank_transfer", "Bank Transfer"),
]


class ServiceCatalogue(models.Model):
    """Master list of hospital services and their prices."""
    name = models.CharField(max_length=200, unique=True)
    category = models.CharField(max_length=100)
    base_price = models.DecimalField(max_digits=10, decimal_places=2)
    nhis_covered = models.BooleanField(default=False)
    nhis_coverage_percent = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "service_catalogue"
        ordering = ["category", "name"]

    def __str__(self):
        return f"{self.name} — GHS {self.base_price}"


class Invoice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice_number = models.CharField(max_length=30, unique=True, editable=False,
                                      db_index=True)

    patient = models.ForeignKey(
        Patient, on_delete=models.PROTECT, related_name="invoices"
    )
    nhis_coverage_status = models.CharField(
        max_length=20, choices=NHIS_COVERAGE_STATUS, default="not_covered"
    )
    nhis_coverage_percent = models.PositiveSmallIntegerField(default=0)
    nhis_auth_number = models.CharField(max_length=50, blank=True)
    payment_method = models.CharField(
        max_length=30, choices=PAYMENT_METHOD, default="cash"
    )
    payment_status = models.CharField(
        max_length=20, choices=PAYMENT_STATUS, default="pending", db_index=True
    )

    # Calculated amounts
    gross_subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhis_deduction = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_payable = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    clinical_billing_notes = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        StaffUser, null=True, on_delete=models.SET_NULL, related_name="created_invoices"
    )

    class Meta:
        db_table = "invoices"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["patient", "payment_status"]),
            models.Index(fields=["payment_status", "created_at"]),
        ]

    def __str__(self):
        return f"{self.invoice_number} — {self.patient.full_name} — GHS {self.total_payable}"

    def calculate_totals(self):
        """Recalculate totals from line items."""
        self.gross_subtotal = sum(
            item.line_total for item in self.line_items.all()
        )
        self.nhis_deduction = Decimal(self.gross_subtotal) * Decimal(
            self.nhis_coverage_percent
        ) / 100
        self.total_payable = self.gross_subtotal - self.nhis_deduction
        return self

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            from django.utils import timezone
            year = timezone.now().year
            count = Invoice.objects.count() + 8801
            self.invoice_number = f"INV-{year}-{count:04d}"
        super().save(*args, **kwargs)


class InvoiceLineItem(models.Model):
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="line_items"
    )
    service = models.ForeignKey(
        ServiceCatalogue, null=True, blank=True, on_delete=models.SET_NULL
    )
    description = models.CharField(max_length=300)
    quantity = models.PositiveSmallIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = "invoice_line_items"

    def save(self, *args, **kwargs):
        self.line_total = Decimal(self.unit_price) * self.quantity
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.description} x{self.quantity} = GHS {self.line_total}"


class Payment(models.Model):
    """Individual payment transaction against an invoice."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(
        Invoice, on_delete=models.PROTECT, related_name="payments"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=30, choices=PAYMENT_METHOD)
    reference_number = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        StaffUser, null=True, on_delete=models.SET_NULL
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payments"
        ordering = ["-recorded_at"]

    def __str__(self):
        return f"GHS {self.amount} via {self.payment_method} — {self.invoice.invoice_number}"
