from celery import shared_task
import logging

logger = logging.getLogger("akwaaba.audit")


@shared_task
def sync_nhis_claims():
    """Submit pending NHIS claims to the GHS server."""
    from .models import Invoice
    from django.conf import settings
    import requests

    pending = Invoice.objects.filter(
        payment_method="nhis_claim",
        payment_status="pending",
    ).select_related("patient")

    submitted = 0
    for invoice in pending:
        try:
            # Mock NHIS API call — replace with real GHS API endpoint
            nhis_url = settings.HOSPITAL_CONFIG.get("GHS_SERVER_URL", "")
            if not nhis_url:
                continue

            payload = {
                "nhis_number": invoice.patient.nhis_number,
                "invoice_number": invoice.invoice_number,
                "amount": float(invoice.total_payable),
                "services": [
                    {"description": item.description, "amount": float(item.line_total)}
                    for item in invoice.line_items.all()
                ],
            }
            # response = requests.post(f"{nhis_url}/claims", json=payload, timeout=10)
            submitted += 1
        except Exception as e:
            logger.error("NHIS sync failed for %s: %s", invoice.invoice_number, e)

    logger.info("Submitted %d NHIS claims", submitted)
    return submitted


@shared_task
def flag_overdue_invoices():
    """Mark invoices past due date as overdue."""
    from .models import Invoice
    from django.utils import timezone

    updated = Invoice.objects.filter(
        payment_status="pending",
        due_date__lt=timezone.now().date(),
    ).update(payment_status="overdue")

    logger.info("Flagged %d invoices as overdue", updated)
    return updated
