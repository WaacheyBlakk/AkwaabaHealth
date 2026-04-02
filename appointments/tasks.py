from celery import shared_task
import logging

logger = logging.getLogger("akwaaba.audit")


@shared_task
def send_appointment_reminders():
    """Send SMS/email reminders for tomorrow's appointments."""
    from django.utils import timezone
    from .models import Appointment
    from django.core.mail import send_mail
    from django.conf import settings

    tomorrow = (timezone.now() + timezone.timedelta(days=1)).date()
    appointments = Appointment.objects.filter(
        appointment_date=tomorrow,
        status="confirmed",
    ).select_related("patient", "doctor", "department")

    sent = 0
    for appt in appointments:
        if appt.patient.email:
            try:
                send_mail(
                    subject="Appointment Reminder — Akwaaba Health",
                    message=(
                        f"Dear {appt.patient.full_name},\n\n"
                        f"This is a reminder for your appointment tomorrow:\n\n"
                        f"Date: {appt.appointment_date}\n"
                        f"Time: {appt.appointment_time.strftime('%I:%M %p')}\n"
                        f"Doctor: {appt.doctor.full_name}\n"
                        f"Department: {appt.department.name if appt.department else 'General'}\n\n"
                        f"Please arrive 15 minutes early.\n"
                        f"Bring your NHIS card and any previous records.\n\n"
                        f"Akwaaba Health\nSupport: +233 24 123 4567"
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[appt.patient.email],
                    fail_silently=True,
                )
                sent += 1
            except Exception as e:
                logger.error("Reminder email failed for %s: %s", appt.patient.full_name, e)

    logger.info("Sent %d appointment reminders for %s", sent, tomorrow)
    return sent
