from celery import shared_task
import logging

logger = logging.getLogger("akwaaba.audit")


@shared_task(bind=True, max_retries=3)
def notify_critical_result(self, order_id: str):
    """
    HIPAA requirement: critical/abnormal results must be communicated
    to the attending physician within 15 minutes of completion.
    """
    try:
        from .models import LabOrder
        from django.core.mail import send_mail
        from django.conf import settings

        order = LabOrder.objects.select_related(
            "patient", "requesting_clinician"
        ).get(id=order_id)

        if order.critical_result_notified:
            return

        clinician = order.requesting_clinician
        abnormal_items = order.items.filter(is_abnormal=True)

        results_text = "\n".join([
            f"  - {item.test.name}: {item.result_value} {item.result_unit} [{item.result_flag}]"
            for item in abnormal_items
        ])

        send_mail(
            subject=f"CRITICAL LAB RESULT — {order.patient.full_name} [{order.order_id}]",
            message=(
                f"URGENT: Abnormal lab results require immediate attention.\n\n"
                f"Patient: {order.patient.full_name} ({order.patient.patient_id})\n"
                f"Order: {order.order_id}\n"
                f"Requesting Clinician: {clinician.full_name}\n\n"
                f"Abnormal Results:\n{results_text}\n\n"
                f"Per hospital policy, critical results must be reviewed within 15 minutes.\n\n"
                f"Akwaaba Health Laboratory\n+233 24 123 4567"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[clinician.email],
            fail_silently=False,
        )

        from django.utils import timezone
        order.critical_result_notified = True
        order.critical_result_notified_at = timezone.now()
        order.save(update_fields=["critical_result_notified", "critical_result_notified_at"])

        logger.info("Critical result notification sent for %s", order.order_id)

    except Exception as exc:
        logger.error("Critical notification failed for %s: %s", order_id, exc)
        raise self.retry(exc=exc, countdown=60)


@shared_task
def flag_critical_results():
    """Periodic task: ensure all unnotified abnormal results are flagged."""
    from .models import LabOrder
    from django.utils import timezone

    timeout_threshold = timezone.now() - timezone.timedelta(minutes=15)
    unnotified = LabOrder.objects.filter(
        is_abnormal=True,
        status="completed",
        critical_result_notified=False,
        completed_at__lte=timeout_threshold,
    )
    for order in unnotified:
        notify_critical_result.delay(str(order.id))

    return unnotified.count()
