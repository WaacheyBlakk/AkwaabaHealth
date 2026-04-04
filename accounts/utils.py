import logging

from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.conf import settings

from rest_framework.response import Response
from rest_framework import status

security_logger = logging.getLogger("akwaaba.security")


def get_client_ip(request):
    """Extract real client IP, respecting proxies."""
    if not request:
        return "0.0.0.0"

    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()

    return request.META.get("REMOTE_ADDR", "0.0.0.0")


def log_audit(
    actor,
    action,
    description="",
    ip_address=None,
    resource_type="",
    resource_id="",
    request=None,
    patient_id="",
    patient_name="",
    extra_data=None,
):
    """
    Safe helper for AuditLog creation.
    Prevents circular imports and avoids breaking request flow.
    """
    try:
        from .models import AuditLog

        AuditLog.objects.create(
            actor=actor,
            action=action,
            description=description,
            ip_address=ip_address,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else "",
            region=getattr(actor, "region", "") if actor else "",
            department=getattr(actor, "department", None) if actor else None,
            user_agent=(request.META.get("HTTP_USER_AGENT", "")[:500] if request else ""),
            patient_id=patient_id,
            patient_name=patient_name,
            extra_data=extra_data or {},
        )

    except Exception:
        security_logger.error("Audit log failure", exc_info=True)


def send_password_reset_email(user, request=None):
    """
    Sends password reset email safely.
    Works with or without request (e.g., Celery).
    """

    if not user.email:
        security_logger.warning("User has no email: %s", user.pk)
        return

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)

    path = f"/reset-password?uid={uid}&token={token}"

    # Build URL safely
    if request:
        reset_url = request.build_absolute_uri(path)
    else:
        domain = getattr(settings, "FRONTEND_URL", "http://localhost:3000")
        reset_url = f"{domain}{path}"

    message = (
        f"Hello {user.full_name},\n\n"
        f"Click the link below to reset your password:\n{reset_url}\n\n"
        "This link expires soon.\n\n"
        "If you did not request this, ignore this email.\n\n"
        "Akwaaba Health IT Support\n"
        "Support: +233 24 123 4567"
    )

    try:
        send_mail(
            subject="Akwaaba Health — Password Reset Request",
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,  # Prevent API crash
        )
    except Exception:
        security_logger.error("Email send failure", exc_info=True)


def lockout_response(request, credentials=None, *args, **kwargs):
    """Custom response for django-axes lockout."""
    return Response(
        {
            "error": True,
            "message": "Account locked due to too many failed attempts. Try again in 1 hour.",
        },
        status=status.HTTP_423_LOCKED,
    )
