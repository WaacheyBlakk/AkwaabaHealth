from datetime import date, timedelta
from django.db.models import Q, Count
from django.utils import timezone
from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import serializers
import django_filters

from .models import Appointment, Department
from accounts.utils import log_audit, get_client_ip
from patients.views import PatientListSerializer

class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "name", "code", "daily_slot_limit", "is_active"]


class AppointmentListSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source="patient.full_name", read_only=True)
    patient_id_display = serializers.CharField(source="patient.patient_id", read_only=True)
    patient_phone = serializers.CharField(source="patient.phone", read_only=True)
    doctor_name = serializers.CharField(source="doctor.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    type_display = serializers.CharField(source="get_appointment_type_display", read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "id", "appointment_id", "patient_name", "patient_id_display",
            "patient_phone", "doctor_name", "department_name",
            "appointment_date", "appointment_time", "appointment_type",
            "type_display", "status", "status_display", "use_nhis",
            "payment_required", "reason_for_visit",
        ]


class AppointmentCreateSerializer(serializers.ModelSerializer):
    appointment_id = serializers.CharField(read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "appointment_id",
            "patient", "doctor", "department", "appointment_date",
            "appointment_time", "appointment_type", "use_nhis",
            "payment_required", "reason_for_visit", "clinical_notes",
        ]

    def validate(self, data):
        appt_date = data.get("appointment_date")
        appt_time = data.get("appointment_time")
        doctor = data.get("doctor")

        if appt_date and appt_date < date.today():
            raise serializers.ValidationError("Appointment date cannot be in the past.")

        # Check doctor availability
        if doctor and appt_date and appt_time:
            conflict = Appointment.objects.filter(
                doctor=doctor,
                appointment_date=appt_date,
                appointment_time=appt_time,
                status__in=["pending", "confirmed"],
            )
            if self.instance:
                conflict = conflict.exclude(pk=self.instance.pk)
            if conflict.exists():
                raise serializers.ValidationError(
                    "Doctor already has an appointment at this time slot."
                )

        # Check department slot limit
        dept = data.get("department")
        if dept and appt_date:
            daily_count = Appointment.objects.filter(
                department=dept,
                appointment_date=appt_date,
                status__in=["pending", "confirmed"],
            ).count()
            if daily_count >= dept.daily_slot_limit:
                raise serializers.ValidationError(
                    f"{dept.name} is fully booked for {appt_date}."
                )

        return data


class AppointmentStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Appointment.status.field.choices)
    cancellation_reason = serializers.CharField(required=False, allow_blank=True)

class AppointmentFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name="appointment_date", lookup_expr="gte")
    date_to = django_filters.DateFilter(field_name="appointment_date", lookup_expr="lte")
    doctor = django_filters.UUIDFilter(field_name="doctor__id")
    department = django_filters.NumberFilter(field_name="department__id")
    status = django_filters.CharFilter(field_name="status")
    patient_name = django_filters.CharFilter(field_name="patient__full_name",
                                             lookup_expr="icontains")

    class Meta:
        model = Appointment
        fields = ["status", "appointment_type"]


class AppointmentViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    filter_backends = [django_filters.rest_framework.DjangoFilterBackend,
                       filters.SearchFilter, filters.OrderingFilter]
    filterset_class = AppointmentFilter
    search_fields = ["patient__full_name", "patient__patient_id",
                     "doctor__full_name", "appointment_id"]
    ordering_fields = ["appointment_date", "appointment_time", "status", "created_at"]
    ordering = ["appointment_date", "appointment_time"]

    def get_queryset(self):
        return Appointment.objects.select_related(
            "patient", "doctor", "department", "created_by"
        ).all()

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return AppointmentCreateSerializer
        return AppointmentListSerializer

    def perform_create(self, serializer):
        appt = serializer.save(created_by=self.request.user)
        log_audit(
            actor=self.request.user, action="create",
            resource_type="Appointment", resource_id=appt.appointment_id,
            description=f"Appointment created for {appt.patient.full_name}",
            ip_address=get_client_ip(self.request), request=self.request,
            patient_id=appt.patient.patient_id,
            patient_name=appt.patient.full_name,
        )

    @action(detail=True, methods=["patch"], url_path="status")
    def update_status(self, request, pk=None):
        appt = self.get_object()
        serializer = AppointmentStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        appt.status = serializer.validated_data["status"]
        if "cancellation_reason" in serializer.validated_data:
            appt.cancellation_reason = serializer.validated_data["cancellation_reason"]
        appt.save(update_fields=["status", "cancellation_reason", "updated_at"])

        log_audit(
            actor=request.user, action="update",
            resource_type="Appointment", resource_id=appt.appointment_id,
            description=f"Appointment status changed to {appt.status}",
            ip_address=get_client_ip(request), request=request,
            patient_id=appt.patient.patient_id,
            patient_name=appt.patient.full_name,
        )
        return Response(AppointmentListSerializer(appt).data)

    @action(detail=False, methods=["get"], url_path="stats")
    def stats(self, request):
        today = timezone.now().date()
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)

        today_qs = Appointment.objects.filter(appointment_date=today)
        return Response({
            "confirmed_today": today_qs.filter(status="confirmed").count(),
            "pending_today": today_qs.filter(status="pending").count(),
            "cancelled_today": today_qs.filter(status__in=["cancelled", "rescheduled"]).count(),
            "total_today": today_qs.count(),
            "total_this_week": Appointment.objects.filter(
                appointment_date__range=[week_start, week_end]
            ).count(),
        })

    @action(detail=False, methods=["get"], url_path="calendar")
    def calendar(self, request):
        """Return appointments structured for weekly calendar view."""
        from_date_str = request.query_params.get("from_date", str(date.today()))
        try:
            from_date = date.fromisoformat(from_date_str)
        except ValueError:
            from_date = date.today()

        to_date = from_date + timedelta(days=6)
        appointments = Appointment.objects.filter(
            appointment_date__range=[from_date, to_date]
        ).select_related("patient", "doctor", "department")

        calendar_data = {}
        for appt in appointments:
            day_str = appt.appointment_date.isoformat()
            if day_str not in calendar_data:
                calendar_data[day_str] = []
            calendar_data[day_str].append(AppointmentListSerializer(appt).data)

        return Response({"from_date": str(from_date), "to_date": str(to_date),
                         "calendar": calendar_data})

    @action(detail=False, methods=["get"], url_path="export")
    def export_schedule(self, request):
        """Export schedule as CSV data."""
        import csv
        import io
        from django.http import HttpResponse

        date_str = request.query_params.get("date", str(date.today()))
        appointments = Appointment.objects.filter(
            appointment_date=date_str
        ).select_related("patient", "doctor", "department").order_by("appointment_time")

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Time", "Patient", "Patient ID", "Doctor",
                         "Department", "Contact", "Status"])
        for appt in appointments:
            writer.writerow([
                appt.appointment_time.strftime("%I:%M %p"),
                appt.patient.full_name,
                appt.patient.patient_id,
                appt.doctor.full_name,
                appt.department.name if appt.department else "",
                appt.patient.phone,
                appt.get_status_display(),
            ])

        response = HttpResponse(output.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="schedule_{date_str}.csv"'
        return response


class DepartmentViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Department.objects.filter(is_active=True).order_by("name")
    serializer_class = DepartmentSerializer
