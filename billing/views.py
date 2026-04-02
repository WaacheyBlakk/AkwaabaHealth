from decimal import Decimal
from django.db.models import Sum, Count, Q
from django.utils import timezone
from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
import django_filters

from .models import Invoice, InvoiceLineItem, Payment, ServiceCatalogue
from core.permissions import IsBillingStaff
from accounts.utils import log_audit, get_client_ip


# ── Serializers ───────────────────────────────────────────────────────────────

class ServiceCatalogueSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceCatalogue
        fields = ["id", "name", "category", "base_price",
                  "nhis_covered", "nhis_coverage_percent"]


class LineItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLineItem
        fields = ["id", "service", "description", "quantity",
                  "unit_price", "line_total"]
        read_only_fields = ["line_total"]


class InvoiceListSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    nhis_coverage_display = serializers.CharField(
        source="get_nhis_coverage_status_display", read_only=True
    )
    payment_status_display = serializers.CharField(
        source="get_payment_status_display", read_only=True
    )

    class Meta:
        model = Invoice
        fields = [
            "id", "invoice_number", "patient_name", "gross_subtotal",
            "nhis_deduction", "total_payable", "amount_paid",
            "nhis_coverage_status", "nhis_coverage_display",
            "payment_status", "payment_status_display",
            "payment_method", "created_at", "due_date", "paid_at",
        ]


class InvoiceDetailSerializer(serializers.ModelSerializer):
    line_items = LineItemSerializer(many=True)
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_nhis = serializers.CharField(source="patient.nhis_number", read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id", "invoice_number", "patient", "patient_name", "patient_nhis",
            "nhis_coverage_status", "nhis_coverage_percent", "nhis_auth_number",
            "payment_method", "payment_status", "gross_subtotal", "nhis_deduction",
            "total_payable", "amount_paid", "clinical_billing_notes",
            "line_items", "due_date", "paid_at", "created_at",
        ]
        read_only_fields = [
            "invoice_number", "gross_subtotal", "nhis_deduction",
            "total_payable", "created_at",
        ]

    def create(self, validated_data):
        line_items_data = validated_data.pop("line_items", [])
        invoice = Invoice.objects.create(**validated_data)
        for item_data in line_items_data:
            InvoiceLineItem.objects.create(invoice=invoice, **item_data)
        invoice.calculate_totals()
        invoice.save(update_fields=["gross_subtotal", "nhis_deduction", "total_payable"])
        return invoice

    def update(self, instance, validated_data):
        line_items_data = validated_data.pop("line_items", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        if line_items_data is not None:
            instance.line_items.all().delete()
            for item_data in line_items_data:
                InvoiceLineItem.objects.create(invoice=instance, **item_data)
        instance.calculate_totals()
        instance.save()
        return instance


class QuickPaymentSerializer(serializers.Serializer):
    invoice_number = serializers.CharField()
    payment_method = serializers.ChoiceField(choices=Payment.payment_method.field.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reference_number = serializers.CharField(required=False, allow_blank=True)

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Amount must be greater than 0.")
        return value


# ── Filter ────────────────────────────────────────────────────────────────────

class InvoiceFilter(django_filters.FilterSet):
    patient_name = django_filters.CharFilter(field_name="patient__full_name",
                                              lookup_expr="icontains")
    date_from = django_filters.DateFilter(field_name="created_at__date", lookup_expr="gte")
    date_to = django_filters.DateFilter(field_name="created_at__date", lookup_expr="lte")

    class Meta:
        model = Invoice
        fields = ["payment_status", "nhis_coverage_status", "payment_method"]


# ── ViewSets ──────────────────────────────────────────────────────────────────

class InvoiceViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    filterset_class = InvoiceFilter
    search_fields = ["invoice_number", "patient__full_name", "patient__patient_id"]
    ordering = ["-created_at"]

    def get_queryset(self):
        return Invoice.objects.select_related("patient", "created_by").prefetch_related("line_items")

    def get_serializer_class(self):
        if self.action == "list":
            return InvoiceListSerializer
        return InvoiceDetailSerializer

    def perform_create(self, serializer):
        invoice = serializer.save(created_by=self.request.user)
        log_audit(
            actor=self.request.user, action="billing",
            resource_type="Invoice", resource_id=invoice.invoice_number,
            description=f"Invoice {invoice.invoice_number} created for {invoice.patient.full_name}",
            ip_address=get_client_ip(self.request), request=self.request,
            patient_id=invoice.patient.patient_id,
            patient_name=invoice.patient.full_name,
        )

    @action(detail=False, methods=["post"], url_path="quick-payment")
    def quick_payment(self, request):
        """Record a quick payment from the billing dashboard."""
        serializer = QuickPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            invoice = Invoice.objects.get(
                invoice_number=serializer.validated_data["invoice_number"]
            )
        except Invoice.DoesNotExist:
            return Response({"error": "Invoice not found."}, status=status.HTTP_404_NOT_FOUND)

        amount = serializer.validated_data["amount"]
        if amount > (invoice.total_payable - invoice.amount_paid):
            return Response(
                {"error": "Payment exceeds outstanding balance."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payment = Payment.objects.create(
            invoice=invoice,
            amount=amount,
            payment_method=serializer.validated_data["payment_method"],
            reference_number=serializer.validated_data.get("reference_number", ""),
            recorded_by=request.user,
        )

        invoice.amount_paid += amount
        if invoice.amount_paid >= invoice.total_payable:
            invoice.payment_status = "paid"
            invoice.paid_at = timezone.now()
        invoice.save(update_fields=["amount_paid", "payment_status", "paid_at"])

        log_audit(
            actor=request.user, action="billing",
            resource_type="Payment", resource_id=str(payment.id),
            description=f"Payment GHS {amount} recorded for {invoice.invoice_number}",
            ip_address=get_client_ip(request), request=request,
            patient_id=invoice.patient.patient_id,
            patient_name=invoice.patient.full_name,
        )

        return Response({
            "message": "Payment recorded.",
            "invoice_status": invoice.payment_status,
            "amount_paid": float(invoice.amount_paid),
            "outstanding": float(invoice.total_payable - invoice.amount_paid),
        })

    @action(detail=False, methods=["get"], url_path="stats")
    def billing_stats(self, request):
        today = timezone.now().date()
        month_start = today.replace(day=1)
        last_month_start = (month_start - timezone.timedelta(days=1)).replace(day=1)

        this_month_rev = Invoice.objects.filter(
            payment_status="paid", created_at__date__gte=month_start
        ).aggregate(total=Sum("total_payable"))["total"] or 0

        last_month_rev = Invoice.objects.filter(
            payment_status="paid",
            created_at__date__gte=last_month_start,
            created_at__date__lt=month_start,
        ).aggregate(total=Sum("total_payable"))["total"] or 0

        growth = round(
            ((float(this_month_rev) - float(last_month_rev)) / max(float(last_month_rev), 1)) * 100, 1
        )

        return Response({
            "total_monthly_revenue_ghs": float(this_month_rev),
            "revenue_growth_percent": growth,
            "pending_nhis_claims_ghs": float(
                Invoice.objects.filter(
                    payment_method="nhis_claim", payment_status="pending"
                ).aggregate(total=Sum("total_payable"))["total"] or 0
            ),
            "outstanding_balances_ghs": float(
                Invoice.objects.filter(
                    payment_status__in=["pending", "overdue"]
                ).aggregate(
                    total=Sum("total_payable") - Sum("amount_paid")
                )["total"] or 0
            ),
            "transactions_today": Invoice.objects.filter(
                created_at__date=today
            ).count(),
        })

    @action(detail=False, methods=["get"], url_path="export")
    def export_csv(self, request):
        import csv
        import io
        from django.http import HttpResponse

        invoices = Invoice.objects.select_related("patient").filter(
            created_at__date__gte=request.query_params.get(
                "date_from", timezone.now().date().replace(day=1)
            )
        )

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Invoice #", "Patient", "Patient ID", "Amount (GHS)",
            "NHIS Coverage", "Payment Method", "Status", "Date"
        ])
        for inv in invoices:
            writer.writerow([
                inv.invoice_number, inv.patient.full_name,
                inv.patient.patient_id, float(inv.total_payable),
                inv.get_nhis_coverage_status_display(),
                inv.get_payment_method_display(),
                inv.get_payment_status_display(),
                inv.created_at.strftime("%d %b %Y"),
            ])

        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="invoices.csv"'
        return response


# ── Celery Tasks ──────────────────────────────────────────────────────────────
# (imported by celery beat)
