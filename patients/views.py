from django.db.models import Q, Count
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import serializers
import django_filters

from .models import Patient, EmergencyContact, PatientAllergy, PatientChronicCondition
from core.permissions import CanViewPatientRecords
from accounts.utils import log_audit, get_client_ip

class EmergencyContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmergencyContact
        fields = ["id", "contact_name", "relationship", "phone", "address"]


class PatientAllergySerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientAllergy
        fields = ["id", "allergen", "reaction", "severity", "is_critical", "noted_at"]
        read_only_fields = ["noted_at"]


class ChronicConditionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientChronicCondition
        fields = ["id", "condition_name", "icd10_code", "onset_date", "notes", "recorded_at"]
        read_only_fields = ["recorded_at"]


class PatientListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for the Patient Directory list view."""
    age = serializers.IntegerField(read_only=True)
    gender_display = serializers.CharField(source="get_gender_display", read_only=True)
    region_display = serializers.CharField(source="get_region_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id", "patient_id", "full_name", "age", "gender", "gender_display",
            "phone", "nhis_number", "nhis_verified", "region", "region_display",
            "status", "status_display", "admission_type", "created_at",
        ]


class PatientDetailSerializer(serializers.ModelSerializer):
    """Full serializer for Patient Profile view."""
    age = serializers.IntegerField(read_only=True)
    emergency_contact = EmergencyContactSerializer(read_only=True)
    allergies = PatientAllergySerializer(many=True, read_only=True)
    chronic_conditions = ChronicConditionSerializer(many=True, read_only=True)
    gender_display = serializers.CharField(source="get_gender_display", read_only=True)
    region_display = serializers.CharField(source="get_region_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Patient
        fields = [
            "id", "patient_id", "full_name", "date_of_birth", "age",
            "gender", "gender_display", "blood_group", "marital_status",
            "religion", "occupation", "nationality", "phone", "email",
            "residential_address", "ghana_digital_address", "region", "region_display",
            "nhis_number", "nhis_verified", "nhis_expiry_date",
            "status", "status_display", "admission_type",
            "emergency_contact", "allergies", "chronic_conditions",
            "id_document", "created_at", "updated_at",
        ]
        read_only_fields = ["patient_id", "created_at", "updated_at"]


class PatientCreateUpdateSerializer(serializers.ModelSerializer):
    emergency_contact = EmergencyContactSerializer(required=False)
    patient_id = serializers.CharField(read_only=True)
    class Meta:
        model = Patient
        fields = [
            "id",
            "patient_id",
            "full_name",
            "date_of_birth",
            "gender",
            "blood_group",
            "marital_status",
            "religion",
            "occupation",
            "nationality",
            "phone",
            "email",
            "residential_address",
            "ghana_digital_address",
            "region",
            "nhis_number",
            "nhis_verified",
            "nhis_expiry_date",
            "status",
            "admission_type",
            "id_document",
            "emergency_contact",
        ]
        read_only_fields = ["id", "patient_id"]

    def validate_phone(self, value):
        cleaned = value.replace(" ", "").replace("-", "")
        if not cleaned.startswith("+233") and not cleaned.startswith("0"):
            raise serializers.ValidationError("Phone must be in +233 or 0XX format.")
        return value

    def validate_nhis_number(self, value):
        if value:
            qs = Patient.objects.filter(nhis_number=value)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("NHIS number already registered.")
        return value

    def create(self, validated_data):
        ec_data = validated_data.pop("emergency_contact", None)
        patient = Patient.objects.create(**validated_data)
        if ec_data:
            EmergencyContact.objects.create(patient=patient, **ec_data)
        return patient

    def update(self, instance, validated_data):
        ec_data = validated_data.pop("emergency_contact", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if ec_data:
            EmergencyContact.objects.update_or_create(
                patient=instance, defaults=ec_data
            )
        return instance

class PatientFilter(django_filters.FilterSet):
    name = django_filters.CharFilter(field_name="full_name", lookup_expr="icontains")
    region = django_filters.CharFilter(field_name="region")
    status = django_filters.CharFilter(field_name="status")
    nhis_covered = django_filters.BooleanFilter(field_name="nhis_verified")
    min_age = django_filters.NumberFilter(method="filter_min_age")
    max_age = django_filters.NumberFilter(method="filter_max_age")

    class Meta:
        model = Patient
        fields = ["region", "status", "gender", "blood_group"]

    def filter_min_age(self, queryset, name, value):
        from django.utils import timezone
        from datetime import date
        cutoff = date(timezone.now().year - int(value), 1, 1)
        return queryset.filter(date_of_birth__lte=cutoff)

    def filter_max_age(self, queryset, name, value):
        from django.utils import timezone
        from datetime import date
        cutoff = date(timezone.now().year - int(value), 12, 31)
        return queryset.filter(date_of_birth__gte=cutoff)

class PatientViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, CanViewPatientRecords]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_class = PatientFilter
    search_fields = ["full_name", "patient_id", "nhis_number", "phone"]
    ordering_fields = ["full_name", "patient_id", "created_at", "date_of_birth"]
    ordering = ["full_name"]

    def get_queryset(self):
        return Patient.objects.select_related(
            "emergency_contact", "registered_by"
        ).prefetch_related("allergies", "chronic_conditions")

    def get_serializer_class(self):
        if self.action == "list":
            return PatientListSerializer
        if self.action in ("create", "update", "partial_update"):
            return PatientCreateUpdateSerializer
        return PatientDetailSerializer

    def perform_create(self, serializer):
        patient = serializer.save(registered_by=self.request.user)
        log_audit(
            actor=self.request.user, action="create",
            resource_type="Patient", resource_id=patient.patient_id,
            description=f"New patient registered: {patient.full_name}",
            ip_address=get_client_ip(self.request),
            request=self.request,
            patient_id=patient.patient_id,
            patient_name=patient.full_name,
        )

    def perform_update(self, serializer):
        patient = serializer.save()
        log_audit(
            actor=self.request.user, action="update",
            resource_type="Patient", resource_id=patient.patient_id,
            description=f"Patient record updated: {patient.full_name}",
            ip_address=get_client_ip(self.request),
            request=self.request,
            patient_id=patient.patient_id,
            patient_name=patient.full_name,
        )

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        log_audit(
            actor=request.user, action="view",
            resource_type="Patient", resource_id=instance.patient_id,
            description=f"Viewed patient record: {instance.full_name}",
            ip_address=get_client_ip(request),
            request=request,
            patient_id=instance.patient_id,
            patient_name=instance.full_name,
        )
        return super().retrieve(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="stats")
    def stats(self, request):
        """Patient directory header stats."""
        from django.db.models import Count
        total = Patient.objects.count()
        nhis_covered = Patient.objects.filter(nhis_verified=True).count()
        nhis_pct = round((nhis_covered / total * 100), 1) if total else 0

        from django.utils import timezone
        today = timezone.now().date()
        new_today = Patient.objects.filter(created_at__date=today).count()

        top_region = (
            Patient.objects.values("region")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
            .first()
        )

        return Response({
            "total_patients": total,
            "active_nhis_percent": nhis_pct,
            "nhis_verified_count": nhis_covered,
            "new_registrations_today": new_today,
            "top_region": top_region["region"].replace("_", " ").title() if top_region else "",
            "top_region_patient_count": top_region["cnt"] if top_region else 0,
        })

    @action(detail=False, methods=["get"], url_path="search")
    def global_search(self, request):
        """Quick global search: name, ID, or NHIS number."""
        q = request.query_params.get("q", "").strip()
        if len(q) < 3:
            return Response({"results": []})

        patients = Patient.objects.filter(
            Q(full_name__icontains=q)
            | Q(patient_id__icontains=q)
            | Q(nhis_number__icontains=q)
            | Q(phone__icontains=q)
        )[:10]

        return Response({"results": PatientListSerializer(patients, many=True).data})
