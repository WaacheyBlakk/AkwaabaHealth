from celery import shared_task
from django.core.mail import send_mail
from django.conf import settings
import logging

logger = logging.getLogger("akwaaba.audit")


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_welcome_email(self, user_id: str, temp_password: str):
    """Send welcome email with temp password to new staff member."""
    try:
        from .models import StaffUser
        user = StaffUser.objects.get(id=user_id)
        send_mail(
            subject="Welcome to Akwaaba Health HMS — Your Login Credentials",
            message=(
                f"Dear {user.full_name},\n\n"
                f"Your staff account has been created on the Akwaaba Health HMS.\n\n"
                f"Staff ID: {user.staff_id}\n"
                f"Temporary Password: {temp_password}\n\n"
                f"You MUST change your password on first login.\n"
                f"Please also set up your MFA authenticator app.\n\n"
                f"Portal: https://yourdomain.com\n"
                f"Support: +233 24 123 4567\n\n"
                f"Akwaaba Health IT Team\n"
                f"Ministry of Health Certified"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        logger.info("Welcome email sent to staff %s", user.staff_id)
    except Exception as exc:
        logger.error("Failed to send welcome email: %s", exc)
        raise self.retry(exc=exc)


@shared_task
def cleanup_expired_sessions():
    """Remove expired session records."""
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session
    from django.utils import timezone
    deleted, _ = Session.objects.filter(expire_date__lt=timezone.now()).delete()
    logger.info("Cleaned up %d expired sessions", deleted)
    return deleted
