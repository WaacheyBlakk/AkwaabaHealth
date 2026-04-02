import logging
from django.utils import timezone
from django.conf import settings
from .utils import get_client_ip, log_audit

audit_logger = logging.getLogger("akwaaba.audit")
security_logger = logging.getLogger("akwaaba.security")

# Paths that don't require session refresh
EXEMPT_PATHS = [
    "/api/v1/auth/login/",
    "/api/v1/auth/token/refresh/",
    "/api/v1/health/",
]


class AuditLogMiddleware:
    """
    Logs all write operations (POST/PUT/PATCH/DELETE) to the audit trail.
    """
    WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        if (request.method in self.WRITE_METHODS
                and hasattr(request, "user")
                and request.user.is_authenticated
                and response.status_code < 400):

            action = {
                "POST": "create",
                "PUT": "update",
                "PATCH": "update",
                "DELETE": "delete",
            }.get(request.method, "action")

            audit_logger.info(
                "user=%s method=%s path=%s status=%s ip=%s",
                request.user.staff_id,
                request.method,
                request.path,
                response.status_code,
                get_client_ip(request),
            )

        return response


class HIPAASessionMiddleware:
    """
    Enforces session timeout (30 min inactivity) per HIPAA requirements.
    Resets the timer on each request.
    """
    SESSION_TIMEOUT = getattr(settings, "SESSION_COOKIE_AGE", 1800)

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (request.path not in EXEMPT_PATHS
                and hasattr(request, "user")
                and request.user.is_authenticated):

            last_activity = request.session.get("last_activity")
            now = timezone.now().timestamp()

            if last_activity:
                elapsed = now - last_activity
                if elapsed > self.SESSION_TIMEOUT:
                    security_logger.info(
                        "Session expired | user=%s | elapsed=%.0fs",
                        request.user.staff_id, elapsed
                    )
                    request.session.flush()

            request.session["last_activity"] = now

        return self.get_response(request)
