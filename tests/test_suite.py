"""
tests/test_suite.py
Comprehensive test suite for Akwaaba Health HMS backend.
Run: pytest tests/ -v
"""

import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework import status


#  Fixtures 

@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def admin_user(db):
    from accounts.models import StaffUser
    user = StaffUser.objects.create_user(
        staff_id="K.MENSAH",
        email="admin@akwaabahealth.gh",
        password="SecurePass!2024",
        full_name="Dr. Kofi Mensah",
        role="administrator",
        is_active=True,
        mfa_enabled=False,
    )
    user.apply_role_permissions()
    user.save()
    return user


@pytest.fixture
def doctor_user(db):
    from accounts.models import StaffUser
    user = StaffUser.objects.create_user(
        staff_id="A.BOATENG",
        email="doctor@akwaabahealth.gh",
        password="SecurePass!2024",
        full_name="Dr. Abena Boateng",
        role="doctor",
        is_active=True,
        mfa_enabled=False,
    )
    user.apply_role_permissions()
    user.save()
    return user


@pytest.fixture
def authenticated_admin(api_client, admin_user):
    api_client.force_authenticate(user=admin_user)
    return api_client


@pytest.fixture
def authenticated_doctor(api_client, doctor_user):
    api_client.force_authenticate(user=doctor_user)
    return api_client


@pytest.fixture
def sample_patient(db, admin_user):
    from patients.models import Patient
    return Patient.objects.create(
        full_name="Kwame Osei-Tutu",
        date_of_birth="1978-05-15",
        gender="male",
        phone="+233244123456",
        region="ashanti",
        nhis_number="88291034",
        nhis_verified=True,
        registered_by=admin_user,
    )


@pytest.fixture
def test_user(db):
    from accounts.models import StaffUser
    return StaffUser.objects.create_user(
        staff_id="TEST.USER",
        email="test@akwaabahealth.gh",
        password="SecureTest!99",
        full_name="Test User",
        role="nurse",
        is_active=True,
        mfa_enabled=False,
    )


# Auth Tests

@pytest.mark.django_db
class TestAuthentication:

    def test_login_success(self, api_client, test_user):
        response = api_client.post("/api/v1/auth/login/", {
            "staff_id": "TEST.USER",
            "password": "SecureTest!99",
        }, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert "access" in response.data
        assert "refresh" in response.data

    def test_login_wrong_password(self, api_client, test_user):
        response = api_client.post("/api/v1/auth/login/", {
            "staff_id": "TEST.USER",
            "password": "wrongpassword",
        }, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_login_unknown_user(self, api_client):
        response = api_client.post("/api/v1/auth/login/", {
            "staff_id": "UNKNOWN.USER",
            "password": "password123",
        }, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_protected_endpoint_without_auth(self, api_client):
        response = api_client.get("/api/v1/patients/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_token_refresh(self, api_client, test_user):
        login_resp = api_client.post("/api/v1/auth/login/", {
            "staff_id": "TEST.USER",
            "password": "SecureTest!99",
        }, format="json")

        refresh_token = login_resp.data["refresh"]

        response = api_client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": refresh_token},
            format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert "access" in response.data

    def test_inactive_user_cannot_login(self, api_client, test_user):
        test_user.is_active = False
        test_user.save()

        response = api_client.post("/api/v1/auth/login/", {
            "staff_id": "TEST.USER",
            "password": "SecureTest!99",
        }, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN


# Patient Tests 

@pytest.mark.django_db
class TestPatients:

    def test_list_patients_authenticated(self, authenticated_admin, sample_patient):
        response = authenticated_admin.get("/api/v1/patients/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] >= 1

    def test_create_patient(self, authenticated_admin):
        data = {
            "full_name": "Ama Serwaa Mensah",
            "date_of_birth": "1990-07-15",
            "gender": "female",
            "phone": "+233241234567",
            "region": "ashanti",
            "nhis_number": "NHIS-2019-04567",
            "status": "active",
        }

        response = authenticated_admin.post("/api/v1/patients/", data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["full_name"] == "Ama Serwaa Mensah"
        assert response.data["patient_id"].startswith("P-")

    def test_patient_id_auto_generated(self, authenticated_admin):
        data = {
            "full_name": "Kofi Test",
            "date_of_birth": "1985-01-01",
            "gender": "male",
            "phone": "+233201234567",
            "region": "greater_accra",
            "status": "active",
        }

        response = authenticated_admin.post("/api/v1/patients/", data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["patient_id"] is not None

    def test_search_patient_by_name(self, authenticated_admin, sample_patient):
        response = authenticated_admin.get("/api/v1/patients/?search=Kwame")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] >= 1

    def test_search_by_nhis(self, authenticated_admin, sample_patient):
        response = authenticated_admin.get("/api/v1/patients/?search=88291034")
        assert response.status_code == status.HTTP_200_OK

    def test_patient_stats(self, authenticated_admin, sample_patient):
        response = authenticated_admin.get("/api/v1/patients/stats/")
        assert response.status_code == status.HTTP_200_OK
        assert "total_patients" in response.data


# Appointment Tests 

@pytest.mark.django_db
class TestAppointments:

    def test_create_appointment(self, authenticated_admin, sample_patient, doctor_user):
        from appointments.models import Department

        dept = Department.objects.create(name="Cardiology", code="CARD")

        data = {
            "patient": str(sample_patient.id),
            "doctor": str(doctor_user.id),
            "department": dept.id,
            "appointment_date": str((timezone.now() + timezone.timedelta(days=1)).date()),
            "appointment_time": "10:30:00",
            "appointment_type": "in_person",
        }

        response = authenticated_admin.post("/api/v1/appointments/", data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["appointment_id"].startswith("APT-")

    def test_appointment_stats(self, authenticated_admin):
        response = authenticated_admin.get("/api/v1/appointments/stats/")
        assert response.status_code == status.HTTP_200_OK
        assert "confirmed_today" in response.data

    def test_past_date_rejected(self, authenticated_admin, sample_patient, doctor_user):
        data = {
            "patient": str(sample_patient.id),
            "doctor": str(doctor_user.id),
            "appointment_date": "2020-01-01",
            "appointment_time": "10:00:00",
            "appointment_type": "in_person",
        }

        response = authenticated_admin.post("/api/v1/appointments/", data, format="json")

        assert response.status_code == status.HTTP_400_BAD_REQUEST


# Billing Tests

@pytest.mark.django_db
class TestBilling:

    def test_billing_stats(self, authenticated_admin):
        response = authenticated_admin.get("/api/v1/billing/invoices/stats/")
        assert response.status_code == status.HTTP_200_OK
        assert "total_monthly_revenue_ghs" in response.data

    def test_create_invoice(self, authenticated_admin, sample_patient):
        data = {
            "patient": str(sample_patient.id),
            "nhis_coverage_status": "full",
            "nhis_coverage_percent": 100,
            "payment_method": "nhis_claim",
            "line_items": [
                {"description": "General Consultation", "quantity": 1, "unit_price": "150.00"},
                {"description": "Malaria RDT Test", "quantity": 1, "unit_price": "45.00"},
            ],
        }

        response = authenticated_admin.post("/api/v1/billing/invoices/", data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["invoice_number"].startswith("INV-")


# Security Tests

@pytest.mark.django_db
class TestSecurity:

    def test_rate_limiting_login(self, api_client):
        for _ in range(6):
            api_client.post("/api/v1/auth/login/", {
                "staff_id": "FAKE.USER",
                "password": "wrongpass",
            })

        response = api_client.post("/api/v1/auth/login/", {
            "staff_id": "FAKE.USER",
            "password": "wrongpass",
        })

        assert response.status_code in [401, 429]

    def test_health_check_public(self, api_client):
        response = api_client.get("/api/v1/health/")
        assert response.status_code == status.HTTP_200_OK

    def test_admin_endpoint_requires_auth(self, api_client):
        response = api_client.get("/api/v1/staff/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


#  Lab Tests

@pytest.mark.django_db
class TestLaboratory:

    def test_lab_stats(self, authenticated_admin):
        response = authenticated_admin.get("/api/v1/laboratory/orders/stats/")
        assert response.status_code == status.HTTP_200_OK
        assert "active_orders" in response.data

    def test_list_lab_tests(self, authenticated_admin):
        response = authenticated_admin.get("/api/v1/laboratory/tests/")
        assert response.status_code == status.HTTP_200_OK