import logging
from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status

logger = logging.getLogger("akwaaba.security")


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)

    if response is not None:
        request = context.get("request")
        user = getattr(request, "user", None)
        view = context.get("view")

        error_data = {
            "error": True,
            "status_code": response.status_code,
            "message": _extract_message(response.data),
            "details": response.data,
        }

        # Log 4xx/5xx errors for audit
        if response.status_code >= 400:
            logger.warning(
                "API error %s | user=%s | view=%s | detail=%s",
                response.status_code,
                getattr(user, "staff_id", "anon"),
                getattr(view, "__class__", {__name__: "unknown"}).__name__,
                response.data,
            )

        return Response(error_data, status=response.status_code)

    return response


def _extract_message(data):
    if isinstance(data, dict):
        if "detail" in data:
            return str(data["detail"])
        for key, val in data.items():
            if isinstance(val, list) and val:
                return f"{key}: {val[0]}"
        return "Request failed."
    if isinstance(data, list) and data:
        return str(data[0])
    return str(data)
