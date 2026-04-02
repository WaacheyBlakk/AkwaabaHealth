from django.utils import timezone
from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
import django_filters

from .models import LabOrder, LabOrderItem, LabTest
from core.permissions import IsLabTechnician, IsDoctor
from accounts.utils import log_audit, get_client_ip

class LabTestSerializer(serializers.ModelSerializer):
    class Meta:
        model = LabTest
        fields = [
            "id", "name", "short_code", "category", "default_sample_type",
            "normal_range_text", "unit", "price_ghs", "nhis_covered",
            "turnaround_hours",
        ]


class LabOrderItemSerializer(serializers.ModelSerializer):
    test_name = serializers.CharField(source="test.name", read_only=True)
    test_price = serializers.DecimalField(source="test.price_ghs",
                                          max_digits=10, decimal_places=2, read_only=True)
    urgency_display = serializers.CharField(source="get_urgency_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = LabOrderItem
        fields = [
            "id", "test", "test_name", "test_price", "sample_type", "urgency",
            "urgency_display", "status", "status_display", "result_value",
            "result_unit", "reference_range", "result_flag", "is_abnormal",
            "result_notes", "result_recorded_at",
        ]
        read_only_fields = ["result_recorded_at"]


class RecordResultSerializer(serializers.Serializer):
    result_value = serializers.CharField()
    result_unit = serializers.CharField(required=False, allow_blank=True)
    result_flag = serializers.CharField(required=False, allow_blank=True)
    result_notes = serializers.CharField(required=False, allow_blank=True)
    is_abnormal = serializers.BooleanField(default=False)


class LabOrderListSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_phone = serializers.CharField(source="patient.phone", read_only=True)
    clinician_name = serializers.CharField(
        source="requesting_clinician.full_name", read_only=True
    )
    urgency_display = serializers.CharField(source="get_urgency_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    item_count = serializers.IntegerField(source="items.count", read_only=True)

    class Meta:
        model = LabOrder
        fields = [
            "id", "order_id", "patient_name", "patient_phone", "clinician_name",
            "urgency", "urgency_display", "status", "status_display",
            "is_abnormal", "critical_result_notified",
            "collection_location", "created_at", "item_count",
        ]


class LabOrderDetailSerializer(serializers.ModelSerializer):
    items = LabOrderItemSerializer(many=True)
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_nhis = serializers.CharField(source="patient.nhis_number", read_only=True)
    clinician_name = serializers.CharField(
        source="requesting_clinician.full_name", read_only=True
    )

    class Meta:
        model = LabOrder
        fields = [
            "id", "order_id", "patient", "patient_name", "patient_nhis",
            "requesting_clinician", "clinician_name", "assigned_technician",
            "urgency", "status", "collection_location", "clinical_justification",
            "nhis_auth_number", "use_nhis",
            "preferred_collection_date", "preferred_collection_time",
            "sample_collected_at", "completed_at",
            "is_abnormal", "critical_result_notified",
            "pathologist_signed_at", "items", "created_at",
        ]
        read_only_fields = [
            "order_id", "created_at", "completed_at", "pathologist_signed_at"
        ]

    def create(self, validated_data):
        items_data = validated_data.pop("items", [])
        order = LabOrder.objects.create(**validated_data)
        for item_data in items_data:
            LabOrderItem.objects.create(lab_order=order, **item_data)
        return order

class LabOrderFilter(django_filters.FilterSet):
    patient_name = django_filters.CharFilter(field_name="patient__full_name",
                                              lookup_expr="icontains")
    urgency = django_filters.CharFilter(field_name="urgency")
    status = django_filters.CharFilter(field_name="status")
    abnormal_only = django_filters.BooleanFilter(field_name="is_abnormal")
    date_from = django_filters.DateFilter(field_name="created_at__date", lookup_expr="gte")

    class Meta:
        model = LabOrder
        fields = ["urgency", "status"]

class LabOrderViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    filterset_class = LabOrderFilter
    search_fields = [
        "order_id", "patient__full_name", "patient__patient_id",
        "requesting_clinician__full_name",
    ]
    ordering = ["-created_at"]

    def get_queryset(self):
        return LabOrder.objects.select_related(
            "patient", "requesting_clinician", "assigned_technician"
        ).prefetch_related("items__test")

    def get_serializer_class(self):
        if self.action == "list":
            return LabOrderListSerializer
        if self.action in ("create", "update", "partial_update"):
            return LabOrderDetailSerializer
        return LabOrderDetailSerializer

    def perform_create(self, serializer):
        order = serializer.save(requesting_clinician=self.request.user)
        log_audit(
            actor=self.request.user, action="create",
            resource_type="LabOrder", resource_id=order.order_id,
            description=f"Lab order created for {order.patient.full_name}",
            ip_address=get_client_ip(self.request), request=self.request,
            patient_id=order.patient.patient_id,
            patient_name=order.patient.full_name,
        )

    @action(detail=True, methods=["post"], url_path="collect-sample")
    def collect_sample(self, request, pk=None):
        order = self.get_object()
        order.status = "sample_collected"
        order.sample_collected_at = timezone.now()
        order.save(update_fields=["status", "sample_collected_at"])
        return Response({"message": "Sample marked as collected.", "order_id": order.order_id})

    @action(detail=True, methods=["post"], url_path="items/(?P<item_id>[^/.]+)/result")
    def record_result(self, request, pk=None, item_id=None):
        """Record result for a specific test item."""
        order = self.get_object()
        try:
            item = order.items.get(id=item_id)
        except LabOrderItem.DoesNotExist:
            return Response({"error": "Test item not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = RecordResultSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        item.result_value = serializer.validated_data["result_value"]
        item.result_unit = serializer.validated_data.get("result_unit", "")
        item.result_flag = serializer.validated_data.get("result_flag", "")
        item.result_notes = serializer.validated_data.get("result_notes", "")
        item.is_abnormal = serializer.validated_data["is_abnormal"]
        item.status = "completed"
        item.result_recorded_at = timezone.now()
        item.result_recorded_by = request.user
        item.save()

        # Update parent order
        order.status = "processing"
        if item.is_abnormal:
            order.is_abnormal = True

        # Check if all items complete
        if not order.items.exclude(status="completed").exists():
            order.status = "completed"
            order.completed_at = timezone.now()

        order.save(update_fields=["status", "completed_at", "is_abnormal"])

        # Trigger critical result notification if abnormal
        if item.is_abnormal and order.urgency in ("urgent", "stat"):
            from laboratory.tasks import notify_critical_result
            notify_critical_result.delay(str(order.id))

        log_audit(
            actor=request.user, action="lab_result",
            resource_type="LabOrderItem", resource_id=str(item.id),
            description=f"Result recorded: {item.test.name} = {item.result_value}",
            ip_address=get_client_ip(request), request=request,
            patient_id=order.patient.patient_id,
            patient_name=order.patient.full_name,
        )
        return Response(LabOrderItemSerializer(item).data)

    @action(detail=True, methods=["post"], url_path="pathologist-sign")
    def pathologist_sign(self, request, pk=None):
        """Pathologist signs off on completed lab results."""
        import hashlib
        order = self.get_object()

        if order.status != "completed":
            return Response(
                {"error": "Order must be completed before signing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        sig = hashlib.sha256(
            f"{order.order_id}:{request.user.staff_id}:{timezone.now().isoformat()}".encode()
        ).hexdigest()

        order.pathologist = request.user
        order.pathologist_signature = sig
        order.pathologist_signed_at = timezone.now()
        order.save(update_fields=["pathologist", "pathologist_signature",
                                   "pathologist_signed_at"])

        return Response({"message": "Results signed by pathologist.", "signed_at": order.pathologist_signed_at})

    @action(detail=False, methods=["get"], url_path="stats")
    def lab_stats(self, request):
        return Response({
            "active_orders": LabOrder.objects.filter(
                status__in=["pending", "sample_collected"]
            ).count(),
            "urgent_requests": LabOrder.objects.filter(
                urgency="urgent", status__in=["pending", "sample_collected"]
            ).count(),
            "processing": LabOrder.objects.filter(status="processing").count(),
            "abnormal_results": LabOrder.objects.filter(
                is_abnormal=True, status="completed",
                critical_result_notified=False
            ).count(),
            "pending_pathologist_signature": LabOrder.objects.filter(
                status="completed", pathologist_signature=""
            ).count(),
        })


class LabTestViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = LabTest.objects.filter(is_active=True).order_by("category", "name")
    serializer_class = LabTestSerializer
    search_fields = ["name", "short_code", "category"]
