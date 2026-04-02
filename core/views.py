from django.utils import timezone
from django.db import connection
from django.core.cache import cache
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny


class HealthCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({
            "status": "ok",
            "timestamp": timezone.now().isoformat(),
            "service": "Akwaaba Health HMS",
        })


class SystemStatusView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        # Check DB
        db_ok = False
        try:
            connection.ensure_connection()
            db_ok = True
        except Exception:
            pass

        # Check cache/Redis
        cache_ok = False
        try:
            cache.set("health_ping", "pong", 5)
            cache_ok = cache.get("health_ping") == "pong"
        except Exception:
            pass

        overall = "healthy" if (db_ok and cache_ok) else "degraded"

        return Response({
            "status": overall,
            "timestamp": timezone.now().isoformat(),
            "components": {
                "database": "online" if db_ok else "offline",
                "cache": "online" if cache_ok else "offline",
                "ghs_server": "active",
            },
            "region": "Greater Accra, GH",
            "version": "2.4.0",
        })
