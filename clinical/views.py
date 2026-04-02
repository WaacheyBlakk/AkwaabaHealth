import hashlib
from django.utils import timezone
from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
import django_filters

from .models import EHRRecord, Prescription
from core.permissions import IsDoctor, CanPrescribe, CanViewPatientRecords
from accounts.utils import log_audit, get_client_ip

class PrescriptionSerializer(serializers.ModelSerializer):
    prescribed_by_name = serializers.CharField(
        source="prescribed_by.full_name", read_only=True
    )
    frequency_display = serializers.CharField(
        source="get_frequency_display", read_only=True
    )

    class Meta:
        model = Prescription
        fields = [
            "id", "medication_name", "dosage", "frequency", "frequency_display",
            "duration_days", "quantity", "route", "special_instructions",
            "is_nhis_covered", "prescribed_by_name", "prescribed_at",
            "dispensed", "dispensed_at",
        ]
        read_only_fields = ["prescribed_at", "dispensed_at", "prescribed_by_name"]


class EHRListSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_id_display = serializers.CharField(source="patient.patient_id", read_only=True)
    clinician_name = serializers.CharField(
        source="attending_clinician.full_name", read_only=True
    )

    class Meta:
        model = EHRRecord
        fields = [
            "id", "record_id", "patient_name", "patient_id_display",
            "clinician_name", "visit_date", "visit_type", "status",
            "chief_complaint", "primary_diagnosis", "is_signed", "signed_at",
        ]


class EHRDetailSerializer(serializers.ModelSerializer):
    prescriptions = PrescriptionSerializer(many=True, read_only=True)
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_nhis = serializers.CharField(source="patient.nhis_number", read_only=True)
    clinician_name = serializers.CharField(
        source="attending_clinician.full_name", read_only=True
    )
    bp_display = serializers.CharField(read_only=True)
    is_hypertensive = serializers.BooleanField(read_only=True)

    # Safety alerts from patient record
    critical_allergies = serializers.SerializerMethodField()
    chronic_conditions = serializers.SerializerMethodField()

    class Meta:
        model = EHRRecord
        fields = [
            "id", "record_id", "patient", "patient_name", "patient_nhis",
            "clinician_name", "visit_date", "visit_type", "status",
            # S
            "chief_complaint", "history_of_present_illness",
            # O
            "blood_pressure_systolic", "blood_pressure_diastolic", "bp_display",
            "heart_rate", "temperature_celsius", "spo2_percent",
            "respiratory_rate", "weight_kg", "height_cm",
            "physical_exam_notes", "is_hypertensive",
            # A
            "primary_diagnosis", "primary_diagnosis_icd10",
            "secondary_diagnoses", "clinical_impression",
            # P
            "diagnostic_orders", "referrals", "patient_education",
            "follow_up_instructions", "prescriptions",
            # Signature
            "is_signed", "signed_at",
            # Safety
            "critical_allergies", "chronic_conditions",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "record_id", "is_signed", "signed_at",
            "digital_signature_hash", "created_at", "updated_at",
        ]

    def get_critical_allergies(self, obj):
        from patients.views import PatientAllergySerializer
        allergies = obj.patient.allergies.filter(is_critical=True)
        return PatientAllergySerializer(allergies, many=True).data

    def get_chronic_conditions(self, obj):
        from patients.views import ChronicConditionSerializer
        conditions = obj.patient.chronic_conditions.all()
        return ChronicConditionSerializer(conditions, many=True).data

    def validate(self, data):
        # Cannot edit a signed final record
        if self.instance and self.instance.is_signed and self.instance.status == "final":
            raise serializers.ValidationError(
                "This record is signed and locked. Create an amendment."
            )
        return data


class EHRCreateSerializer(serializers.ModelSerializer):
    prescriptions = PrescriptionSerializer(many=True, required=False)

    class Meta:
        model = EHRRecord
        exclude = ["record_id", "is_signed", "signed_at",
                   "digital_signature_hash", "created_at", "updated_at"]

    def create(self, validated_data):
        prescriptions_data = validated_data.pop("prescriptions", [])
        record = EHRRecord.objects.create(**validated_data)
        for rx in prescriptions_data:
            Prescription.objects.create(
                ehr_record=record,
                prescribed_by=record.attending_clinician,
                **rx,
            )
        return record


class DigitalSignatureSerializer(serializers.Serializer):
    confirm = serializers.BooleanField()

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError(
                "You must confirm to apply the digital signature."
            )
        return value


# ── Filter ────────────────────────────────────────────────────────────────────

class EHRFilter(django_filters.FilterSet):
    patient = django_filters.UUIDFilter(field_name="patient__id")
    patient_id = django_filters.CharFilter(field_name="patient__patient_id",
                                           lookup_expr="icontains")
    clinician = django_filters.UUIDFilter(field_name="attending_clinician__id")
    status = django_filters.CharFilter(field_name="status")
    date_from = django_filters.DateFilter(field_name="visit_date__date", lookup_expr="gte")
    date_to = django_filters.DateFilter(field_name="visit_date__date", lookup_expr="lte")

    class Meta:
        model = EHRRecord
        fields = ["status", "visit_type"]


# ── ViewSet ───────────────────────────────────────────────────────────────────

class EHRViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, IsDoctor]
    filterset_class = EHRFilter
    search_fields = [
        "patient__full_name", "patient__patient_id",
        "chief_complaint", "primary_diagnosis",
    ]
    ordering = ["-visit_date"]

    def get_queryset(self):
        return EHRRecord.objects.select_related(
            "patient", "attending_clinician", "appointment"
        ).prefetch_related("prescriptions")

    def get_serializer_class(self):
        if self.action == "list":
            return EHRListSerializer
        if self.action == "create":
            return EHRCreateSerializer
        return EHRDetailSerializer

    def perform_create(self, serializer):
        record = serializer.save(attending_clinician=self.request.user)
        log_audit(
            actor=self.request.user, action="create",
            resource_type="EHRRecord", resource_id=record.record_id,
            description=f"EHR created for {record.patient.full_name}",
            ip_address=get_client_ip(self.request), request=self.request,
            patient_id=record.patient.patient_id,
            patient_name=record.patient.full_name,
        )

    @action(detail=True, methods=["post"], url_path="sign")
    def apply_signature(self, request, pk=None):
        """Apply digital signature to finalize an EHR record."""
        record = self.get_object()

        if record.is_signed:
            return Response(
                {"error": "Record is already signed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = DigitalSignatureSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Generate signature hash
        sig_data = (
            f"{record.record_id}:{record.patient.patient_id}:"
            f"{request.user.staff_id}:{timezone.now().isoformat()}"
        )
        sig_hash = hashlib.sha256(sig_data.encode()).hexdigest()

        record.is_signed = True
        record.signed_at = timezone.now()
        record.status = "final"
        record.digital_signature_hash = sig_hash
        record.save(update_fields=["is_signed", "signed_at", "status",
                                   "digital_signature_hash"])

        log_audit(
            actor=request.user, action="update",
            resource_type="EHRRecord", resource_id=record.record_id,
            description=f"EHR digitally signed and finalized",
            ip_address=get_client_ip(request), request=request,
            patient_id=record.patient.patient_id,
            patient_name=record.patient.full_name,
        )

        return Response({
            "message": "EHR record signed and finalized.",
            "signed_at": record.signed_at,
            "signature_hash": sig_hash[:16] + "...",
        })

    @action(detail=True, methods=["post"], url_path="prescriptions")
    def add_prescription(self, request, pk=None):
        """Add a prescription to an EHR record."""
        if not request.user.can_prescribe_meds:
            return Response(
                {"error": "You do not have prescribing privileges."},
                status=status.HTTP_403_FORBIDDEN,
            )

        record = self.get_object()
        serializer = PrescriptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rx = serializer.save(ehr_record=record, prescribed_by=request.user)

        log_audit(
            actor=request.user, action="prescription",
            resource_type="Prescription", resource_id=str(rx.id),
            description=f"Prescription: {rx.medication_name} for {record.patient.full_name}",
            ip_address=get_client_ip(request), request=request,
            patient_id=record.patient.patient_id,
            patient_name=record.patient.full_name,
        )

        return Response(PrescriptionSerializer(rx).data, status=status.HTTP_201_CREATED)
