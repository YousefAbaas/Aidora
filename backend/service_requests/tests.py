import threading
import time
from unittest.mock import patch

from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings

from accounts.models import (
    Notification,
    RefugeeProfile,
    User,
    VolunteerApplication,
    VolunteerProfile,
)
from organizations.models import Organization, Service

from .models import ServiceRequest, Task


class ServiceRequestModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="test_refugee",
            email="refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )

        self.refugee = self.user.refugee_profile

        self.service = Service.objects.create(
            name="Test Food Service",
            description="Test food service.",
            icon="food",
            service_type="food",
        )

        self.organization = Organization.objects.create(
            name="Test Organization",
            title="Test Organization Title",
            about="Test organization description.",
        )

    def test_service_request_defaults_are_correct(self):
        request = ServiceRequest.objects.create(
            refugee=self.refugee,
            service=self.service,
            family_members=3,
            description="Need food assistance.",
            location="Test Location",
        )

        self.assertEqual(request.status, "pending")
        self.assertEqual(request.urgency_level, "normal")
        self.assertEqual(request.family_members, 3)

    def test_service_request_can_be_assigned_to_organization(self):
        request = ServiceRequest.objects.create(
            refugee=self.refugee,
            service=self.service,
            family_members=2,
            description="Need assistance.",
            organization=self.organization,
            location="Test Location",
        )

        self.assertEqual(request.organization, self.organization)
        self.assertEqual(request.refugee, self.refugee)
        self.assertEqual(request.service, self.service)

    def test_task_is_created_with_pending_status(self):
        request = ServiceRequest.objects.create(
            refugee=self.refugee,
            service=self.service,
            family_members=1,
            description="Need assistance.",
            location="Test Location",
        )

        task = Task.objects.create(
            service_request_id=request,
            title="Deliver assistance",
            instructions="Deliver the requested service.",
        )

        self.assertEqual(task.status, "pending")
        self.assertEqual(task.service_request_id, request)
        self.assertIsNone(task.volunteer_id)

class ScanQRAuthorizationTests(TestCase):
    """The QR completion endpoint must require a refugee who owns the request."""

    def setUp(self):
        from rest_framework.test import APIClient
        from rest_framework_simplejwt.tokens import RefreshToken

        self.client = APIClient()
        # These fixtures mint real JWTs directly, so they represent accounts
        # that have already completed email verification.
        self.owner = User.objects.create_user(
            username="owner", email="owner@example.com",
            password="TestPassword123!", role="refugee", is_verified=True,
        )
        self.other = User.objects.create_user(
            username="other", email="other@example.com",
            password="TestPassword123!", role="refugee", is_verified=True,
        )
        service = Service.objects.create(
            name="Svc", description="d", icon="food", service_type="food",
        )
        self.org = Organization.objects.create(name="Org", title="Org", about="a")
        self.req = ServiceRequest.objects.create(
            refugee=self.owner.refugee_profile, service=service, organization=self.org,
            family_members=1, description="x", location="y", status="approved",
        )
        self.volunteer_user = User.objects.create_user(
            username="qr_volunteer",
            email="qr-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = self.volunteer_user.volunteer_profile
        self.volunteer.organization = self.org
        self.volunteer.qr_code = "qr-assigned-volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.save(update_fields=["organization", "qr_code", "profile_completed"])
        self.url = f"/api/requests/{self.req.id}/scan-qr/"
        self._token = lambda u: str(RefreshToken.for_user(u).access_token)

    def test_anonymous_cannot_scan(self):
        r = self.client.post(self.url, {"qr_code": "x"}, format="json", secure=True)
        self.assertEqual(r.status_code, 401)

    def test_other_refugee_gets_404(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.other)}")
        r = self.client.post(self.url, {"qr_code": "x"}, format="json", secure=True)
        self.assertEqual(r.status_code, 404)

    def test_owner_reaches_qr_validation(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}")
        r = self.client.post(self.url, {"qr_code": "not-a-real-code"}, format="json", secure=True)
        self.assertEqual(r.status_code, 400)  # invalid QR, not an auth error

    def test_missing_qr_cannot_match_a_profile_without_generated_qr(self):
        self.volunteer.qr_code = None
        self.volunteer.save(update_fields=["qr_code"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}")

        response = self.client.post(self.url, {}, format="json", secure=True)

        self.assertEqual(response.status_code, 400)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "approved")

    def test_same_organization_but_unassigned_volunteer_cannot_complete_request(self):
        self.volunteer.qr_code = "qr-unassigned-volunteer"
        self.volunteer.save(update_fields=["qr_code"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}")

        response = self.client.post(
            self.url,
            {"qr_code": self.volunteer.qr_code},
            format="json",
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "approved")

    def test_assigned_volunteers_completed_task_can_complete_request(self):
        Task.objects.create(
            service_request_id=self.req,
            volunteer_id=self.volunteer,
            title="Deliver assistance",
            instructions="Confirm the handover",
            status="completed",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}")

        response = self.client.post(
            self.url,
            {"qr_code": self.volunteer.qr_code},
            format="json",
            secure=True,
        )

        self.assertEqual(response.status_code, 200)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "completed")
        self.assertIsNotNone(self.req.received_at)

    def test_volunteer_transferred_to_another_organization_cannot_use_old_qr(self):
        Task.objects.create(
            service_request_id=self.req,
            volunteer_id=self.volunteer,
            title="Previously assigned delivery",
            instructions="Complete delivery before transfer",
            status="completed",
        )
        new_org = Organization.objects.create(
            name="QR Transfer Destination",
            title="QR Transfer Destination",
            about="New organization after volunteer transfer",
        )
        self.volunteer.organization = new_org
        self.volunteer.save(update_fields=["organization"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}"
        )

        response = self.client.post(
            self.url,
            {"qr_code": "qr-assigned-volunteer"},
            format="json",
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "approved")
        self.assertIsNone(self.req.received_at)

    def test_volunteer_qr_from_another_request_cannot_complete_this_request(self):
        other_refugee = User.objects.create_user(
            username="qr_other_request_owner",
            email="qr-other-request-owner@example.com",
            password="TestPassword123!",
            role="refugee",
            is_verified=True,
        )
        other_request = ServiceRequest.objects.create(
            refugee=other_refugee.refugee_profile,
            service=self.req.service,
            organization=self.org,
            family_members=1,
            description="Different request",
            location="Different location",
            status="approved",
        )
        Task.objects.create(
            service_request_id=other_request,
            volunteer_id=self.volunteer,
            title="Different delivery",
            instructions="Complete a different request",
            status="completed",
        )
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}"
        )

        response = self.client.post(
            self.url,
            {"qr_code": self.volunteer.qr_code},
            format="json",
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "approved")
        self.assertIsNone(self.req.received_at)

    def test_assigned_volunteers_pending_task_cannot_complete_request(self):
        Task.objects.create(
            service_request_id=self.req,
            volunteer_id=self.volunteer,
            title="Deliver assistance",
            instructions="Confirm the handover",
            status="pending",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self._token(self.owner)}")

        response = self.client.post(
            self.url,
            {"qr_code": self.volunteer.qr_code},
            format="json",
            secure=True,
        )

        self.assertEqual(response.status_code, 400)
        self.req.refresh_from_db()
        self.assertEqual(self.req.status, "approved")


@override_settings(SECURE_SSL_REDIRECT=False)
class ScanQRVolunteerTransferRaceTests(TransactionTestCase):
    """QR handover must serialize with a volunteer's organization transfer."""

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.old_org_user = User.objects.create_user(
            username="qr_transfer_old_org",
            email="qr-transfer-old-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.old_org = Organization.objects.create(
            name="QR Transfer Old Organization",
            title="QR Transfer Old Organization",
            about="Organization that originally assigned the volunteer",
            user=self.old_org_user,
        )
        self.new_org_user = User.objects.create_user(
            username="qr_transfer_new_org",
            email="qr-transfer-new-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.new_org = Organization.objects.create(
            name="QR Transfer New Organization",
            title="QR Transfer New Organization",
            about="Organization receiving the volunteer",
            user=self.new_org_user,
        )
        self.refugee_user = User.objects.create_user(
            username="qr_transfer_refugee",
            email="qr-transfer-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
            is_verified=True,
        )
        service = Service.objects.create(
            name="QR Transfer Service",
            description="Handover race regression",
            icon="food",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=self.refugee_user.refugee_profile,
            service=service,
            organization=self.old_org,
            family_members=1,
            description="Handover must not race with transfer",
            location="Test location",
            status="approved",
        )
        self.volunteer_user = User.objects.create_user(
            username="qr_transfer_volunteer",
            email="qr-transfer-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = self.volunteer_user.volunteer_profile
        self.volunteer.organization = self.old_org
        self.volunteer.full_name = "QR Transfer Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.verification_pin = "4321"
        self.volunteer.qr_code = "qr-transfer-race-token"
        self.volunteer.save(
            update_fields=[
                "organization",
                "full_name",
                "profile_completed",
                "verification_pin",
                "qr_code",
                "updated_at",
            ]
        )
        Task.objects.create(
            service_request_id=self.request_record,
            volunteer_id=self.volunteer,
            title="Completed handover task",
            instructions="Ready for refugee QR confirmation",
            status="completed",
        )
        self.application = VolunteerApplication.objects.create(
            user=self.volunteer_user,
            organization=self.new_org,
            phone_number="123456789",
            why_volunteer="I want to support the receiving organization.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )
        self.refugee_token = str(
            RefreshToken.for_user(self.refugee_user).access_token
        )
        self.new_org_token = str(
            RefreshToken.for_user(self.new_org_user).access_token
        )
        self.scan_url = (
            f"/api/requests/{self.request_record.pk}/scan-qr/"
        )

    def test_qr_handover_waits_for_transfer_then_rejects_old_qr(self):
        if connection.vendor != "postgresql":
            self.skipTest(
                "This row-lock race regression requires PostgreSQL."
            )

        profile_save_paused = threading.Event()
        release_profile_save = threading.Event()
        scan_started = threading.Event()
        scan_finished = threading.Event()
        worker_backend_pid = {}
        results = {}
        errors = []

        original_profile_save = VolunteerProfile.save

        def pause_transfer_save(profile, *args, **kwargs):
            if (
                profile.pk == self.volunteer.pk
                and profile.organization_id == self.new_org.pk
                and not profile.profile_completed
            ):
                # The approval signal has already acquired select_for_update()
                # on this profile row before it calls save().
                profile_save_paused.set()
                if not release_profile_save.wait(timeout=10):
                    raise TimeoutError(
                        "Timed out waiting to release volunteer profile lock"
                    )
            return original_profile_save(profile, *args, **kwargs)

        def approve_receiving_organization():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.new_org_token}"
                )
                response = client.patch(
                    f"/api/organizations/applications/{self.application.pk}/update-status/",
                    {"status": "approved"},
                    format="json",
                    secure=True,
                )
                results["approval"] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"approval worker: {exc!r}")
            finally:
                connections.close_all()

        def scan_old_organization_handover():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                db = connections["default"]
                db.ensure_connection()
                worker_backend_pid["pid"] = db.connection.get_backend_pid()

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.refugee_token}"
                )
                scan_started.set()
                response = client.post(
                    self.scan_url,
                    {"qr_code": "qr-transfer-race-token"},
                    format="json",
                    secure=True,
                )
                results["scan"] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"scan worker: {exc!r}")
            finally:
                scan_finished.set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_receiving_organization,
            daemon=True,
        )
        scan_thread = threading.Thread(
            target=scan_old_organization_handover,
            daemon=True,
        )

        with (
            patch.object(VolunteerProfile, "save", new=pause_transfer_save),
            patch("accounts.signals.send_verification_pin"),
        ):
            approval_thread.start()
            try:
                self.assertTrue(
                    profile_save_paused.wait(timeout=10),
                    "The transfer approval did not reach the locked profile update.",
                )

                scan_thread.start()
                self.assertTrue(
                    scan_started.wait(timeout=10),
                    "The QR scan worker did not start.",
                )

                # Prove the QR endpoint is waiting on the same profile row lock
                # held by the real application-approval signal.
                deadline = time.monotonic() + 8
                scan_waited_on_profile_lock = False
                while time.monotonic() < deadline:
                    if scan_finished.is_set():
                        break
                    pid = worker_backend_pid.get("pid")
                    if pid is not None:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                SELECT wait_event_type, query
                                FROM pg_stat_activity
                                WHERE pid = %s
                                """,
                                [pid],
                            )
                            activity = cursor.fetchone()
                        if (
                            activity
                            and activity[0] == "Lock"
                            and "accounts_volunteerprofile" in activity[1].lower()
                        ):
                            scan_waited_on_profile_lock = True
                            break
                    time.sleep(0.01)

                self.assertTrue(
                    scan_waited_on_profile_lock,
                    "QR handover did not wait for the in-flight volunteer transfer.",
                )
            finally:
                release_profile_save.set()
                approval_thread.join(timeout=20)
                if scan_thread.ident is not None:
                    scan_thread.join(timeout=20)

        self.assertFalse(
            approval_thread.is_alive(),
            "Transfer approval worker did not finish.",
        )
        self.assertFalse(scan_thread.is_alive(), "QR scan worker did not finish.")
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"][0], 200)
        self.assertEqual(results["scan"][0], 400)
        self.assertEqual(
            results["scan"][1].get("error"),
            "Invalid QR code for this request.",
        )

        self.request_record.refresh_from_db()
        self.volunteer.refresh_from_db()
        self.assertEqual(self.request_record.status, "approved")
        self.assertIsNone(self.request_record.received_at)
        self.assertEqual(self.volunteer.organization, self.new_org)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)



@override_settings(SECURE_SSL_REDIRECT=False)
class RefugeeRequestDetailAuthorizationTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.owner = User.objects.create_user(
            username="request_owner",
            email="request-owner@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        self.other_refugee = User.objects.create_user(
            username="other_refugee",
            email="other-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Private Request Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        organization = Organization.objects.create(
            name="Private Request Org",
            title="Private Request Org",
            about="Test organization",
        )
        self.owner.refugee_profile.sector_name = "Test sector"
        self.owner.refugee_profile.save(update_fields=["sector_name"])

        self.request_record = ServiceRequest.objects.create(
            refugee=self.owner.refugee_profile,
            service=service,
            organization=organization,
            family_members=4,
            description="Private request details",
            location="Private location",
            status="approved",
        )
        self.url = f"/api/requests/{self.request_record.id}/details/"

    def test_other_refugee_cannot_read_request_details(self):
        self.client.force_authenticate(user=self.other_refugee)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_request_owner_can_read_own_details(self):
        self.client.force_authenticate(user=self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["family_members"], 4)


@override_settings(SECURE_SSL_REDIRECT=False)
class VolunteerTaskTransitionSecurityTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.volunteer_user = User.objects.create_user(
            username="task_transition_volunteer",
            email="task-transition-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.other_volunteer = User.objects.create_user(
            username="other_task_volunteer",
            email="other-task-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.other_volunteer.volunteer_profile.profile_completed = True
        self.other_volunteer.volunteer_profile.save(update_fields=["profile_completed"])
        refugee = User.objects.create_user(
            username="task_transition_refugee",
            email="task-transition-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        organization = Organization.objects.create(
            name="Task Transition Org",
            title="Task Transition Org",
            about="Task transition tests",
        )
        other_profile = self.other_volunteer.volunteer_profile
        other_profile.organization = organization
        other_profile.save(update_fields=["organization"])
        service = Service.objects.create(
            name="Task Transition Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=refugee.refugee_profile,
            service=service,
            organization=organization,
            family_members=1,
            description="Test request",
            location="Test location",
            status="approved",
        )
        volunteer_profile = self.volunteer_user.volunteer_profile
        volunteer_profile.organization = organization
        volunteer_profile.profile_completed = True
        volunteer_profile.save(update_fields=["organization", "profile_completed"])
        self.task = Task.objects.create(
            service_request_id=self.request_record,
            volunteer_id=self.volunteer_user.volunteer_profile,
            title="Assigned delivery",
            instructions="Complete the delivery",
            status="pending",
        )
        self.url = f"/api/requests/volunteer/tasks/{self.task.id}/update/"

    def test_rejects_unsupported_task_status(self):
        self.client.force_authenticate(user=self.volunteer_user)
        response = self.client.patch(
            self.url, {"status": "approved"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_failed_task_requires_nonempty_reason(self):
        self.client.force_authenticate(user=self.volunteer_user)
        response = self.client.patch(
            self.url,
            {"status": "failed", "rejection_reason": "   "},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_failed_task_reason_has_a_length_limit(self):
        self.client.force_authenticate(user=self.volunteer_user)
        response = self.client.patch(
            self.url,
            {"status": "failed", "rejection_reason": "x" * 2001},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_assigned_volunteer_can_complete_pending_task(self):
        self.client.force_authenticate(user=self.volunteer_user)
        response = self.client.patch(
            self.url, {"status": "completed"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "completed")
        self.assertEqual(self.task.rejection_reason, "")

    def test_pin_unverified_volunteer_cannot_update_existing_task(self):
        self.volunteer_user.volunteer_profile.profile_completed = False
        self.volunteer_user.volunteer_profile.save(update_fields=["profile_completed"])
        self.client.force_authenticate(user=self.volunteer_user)

        response = self.client.patch(
            self.url, {"status": "completed"}, format="json"
        )
        self.assertEqual(response.status_code, 403)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_another_volunteer_cannot_change_the_task(self):
        self.client.force_authenticate(user=self.other_volunteer)
        response = self.client.patch(
            self.url, {"status": "completed"}, format="json"
        )
        self.assertEqual(response.status_code, 404)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_unverified_volunteer_cannot_read_task_list_or_home(self):
        profile = self.volunteer_user.volunteer_profile
        profile.profile_completed = False
        profile.save(update_fields=["profile_completed"])
        self.client.force_authenticate(user=self.volunteer_user)

        list_response = self.client.get("/api/requests/volunteer/tasks/")
        home_response = self.client.get("/api/requests/volunteer/home/")
        task_detail_response = self.client.get(self.url)

        self.assertEqual(list_response.status_code, 403)
        self.assertEqual(home_response.status_code, 403)
        self.assertEqual(task_detail_response.status_code, 403)

    def test_volunteer_cannot_read_or_update_tasks_from_a_previous_organization(self):
        new_organization = Organization.objects.create(
            name="New Task Transition Org",
            title="New Task Transition Org",
            about="New organization after transfer",
        )
        profile = self.volunteer_user.volunteer_profile
        profile.organization = new_organization
        profile.profile_completed = True
        profile.save(update_fields=["organization", "profile_completed"])
        self.client.force_authenticate(user=self.volunteer_user)

        list_response = self.client.get("/api/requests/volunteer/tasks/")
        home_response = self.client.get("/api/requests/volunteer/home/")
        detail_response = self.client.get(self.url)
        update_response = self.client.patch(
            self.url, {"status": "completed"}, format="json"
        )

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.data["count"], 0)
        self.assertEqual(home_response.status_code, 200)
        self.assertEqual(home_response.data["recent_tasks"], [])
        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(update_response.status_code, 404)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")

    def test_verified_volunteer_can_read_tasks_in_the_current_organization(self):
        self.client.force_authenticate(user=self.volunteer_user)

        list_response = self.client.get("/api/requests/volunteer/tasks/")
        home_response = self.client.get("/api/requests/volunteer/home/")

        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.data["count"], 1)
        self.assertEqual(home_response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in home_response.data["recent_tasks"]],
            [self.task.id],
        )

@override_settings(SECURE_SSL_REDIRECT=False)
class OrganizationRequestActionIsolationTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.owner_user = User.objects.create_user(
            username="request_org_owner",
            email="request-org-owner@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.other_org_user = User.objects.create_user(
            username="request_org_other",
            email="request-org-other@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.owner_org = Organization.objects.create(
            name="Request Owner Org",
            title="Request Owner Org",
            about="Owner organization",
            user=self.owner_user,
        )
        Organization.objects.create(
            name="Request Other Org",
            title="Request Other Org",
            about="Other organization",
            user=self.other_org_user,
        )
        refugee = User.objects.create_user(
            username="org_request_refugee",
            email="org-request-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Org Action Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=refugee.refugee_profile,
            service=service,
            organization=self.owner_org,
            family_members=2,
            description="Sensitive refugee request",
            location="Private location",
            status="pending",
        )
        self.other_org_request = ServiceRequest.objects.create(
            refugee=User.objects.create_user(
                username="other_org_refugee",
                email="other-org-refugee@example.com",
                password="TestPassword123!",
                role="refugee",
            ).refugee_profile,
            service=service,
            organization=self.other_org_user.organization,
            family_members=1,
            description="Another organization's private request",
            location="Another private location",
            status="pending",
        )
        self.details_url = f"/api/requests/org/requests/{self.request_record.id}/"
        self.approve_url = f"/api/requests/org/requests/{self.request_record.id}/approve/"
        self.reject_url = f"/api/requests/org/requests/{self.request_record.id}/reject/"

    def test_organization_request_list_contains_only_its_own_tenant_data(self):
        self.client.force_authenticate(user=self.owner_user)

        response = self.client.get("/api/requests/org/requests/")

        self.assertEqual(response.status_code, 200)
        returned_ids = {item["id"] for item in response.data}
        self.assertEqual(returned_ids, {self.request_record.id})
        self.assertNotIn(self.other_org_request.id, returned_ids)

    def test_status_filter_does_not_expand_the_organization_scope(self):
        self.client.force_authenticate(user=self.owner_user)

        response = self.client.get(
            "/api/requests/org/requests/?status=pending"
        )

        self.assertEqual(response.status_code, 200)
        returned_ids = {item["id"] for item in response.data}
        self.assertEqual(returned_ids, {self.request_record.id})
        self.assertNotIn(self.other_org_request.id, returned_ids)

    def test_other_organization_cannot_read_request_details(self):
        self.client.force_authenticate(user=self.other_org_user)
        response = self.client.get(self.details_url)
        self.assertEqual(response.status_code, 404)

    def test_other_organization_cannot_approve_request(self):
        self.client.force_authenticate(user=self.other_org_user)
        response = self.client.post(self.approve_url, {}, format="json")
        self.assertEqual(response.status_code, 404)
        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "pending")
        self.assertEqual(
            Notification.objects.filter(user=self.request_record.refugee.user).count(),
            0,
        )

    def test_other_organization_cannot_reject_request(self):
        self.client.force_authenticate(user=self.other_org_user)
        response = self.client.post(
            self.reject_url,
            {"rejection_reason": "Not eligible"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "pending")
        self.assertEqual(
            Notification.objects.filter(user=self.request_record.refugee.user).count(),
            0,
        )

    def test_owning_organization_can_approve_request(self):
        self.client.force_authenticate(user=self.owner_user)
        response = self.client.post(self.approve_url, {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "approved")
        self.assertIsNotNone(self.request_record.approved_at)



@override_settings(SECURE_SSL_REDIRECT=False)
class ConcurrentQRScanTests(TransactionTestCase):
    """Concurrent handover scans must produce one successful transition only."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.owner = User.objects.create_user(
            username="concurrent_qr_owner",
            email="concurrent-qr-owner@example.com",
            password="TestPassword123!",
            role="refugee",
            is_verified=True,
        )
        volunteer_user = User.objects.create_user(
            username="concurrent_qr_volunteer",
            email="concurrent-qr-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        service = Service.objects.create(
            name="Concurrent QR Service",
            description="Concurrency test",
            icon="food",
            service_type="food",
        )
        organization = Organization.objects.create(
            name="Concurrent QR Organization",
            title="Concurrent QR Organization",
            about="Concurrency test",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=self.owner.refugee_profile,
            service=service,
            organization=organization,
            family_members=1,
            description="Concurrent handover",
            location="Test location",
            status="approved",
        )
        volunteer = volunteer_user.volunteer_profile
        volunteer.organization = organization
        volunteer.qr_code = "concurrent-qr-volunteer"
        volunteer.profile_completed = True
        volunteer.save(
            update_fields=["organization", "qr_code", "profile_completed"]
        )
        Task.objects.create(
            service_request_id=self.request_record,
            volunteer_id=volunteer,
            title="Completed delivery",
            instructions="Ready for handover",
            status="completed",
        )
        self.url = f"/api/requests/{self.request_record.id}/scan-qr/"
        self.access_token = str(RefreshToken.for_user(self.owner).access_token)

    def test_two_simultaneous_scans_complete_the_request_once(self):
        if connection.vendor != "postgresql":
            self.skipTest(
                "This row-lock concurrency regression requires PostgreSQL."
            )

        barrier = threading.Barrier(2)
        results = []
        errors = []

        def submit_scan():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.access_token}"
                )
                barrier.wait(timeout=10)
                response = client.post(
                    self.url,
                    {"qr_code": "concurrent-qr-volunteer"},
                    format="json",
                    secure=True,
                )
                results.append((response.status_code, response.data))
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connections.close_all()

        workers = [
            threading.Thread(target=submit_scan, daemon=True)
            for _ in range(2)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)

        self.assertFalse(
            any(worker.is_alive() for worker in workers),
            "Concurrent scan requests did not finish within the timeout.",
        )
        self.assertEqual(errors, [], f"Worker request failed: {errors}")
        self.assertEqual(
            sorted(status_code for status_code, _ in results),
            [200, 400],
        )
        self.assertTrue(
            any(
                data.get("error") == "Request already completed"
                for status_code, data in results
                if status_code == 400
            )
        )

        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "completed")
        self.assertIsNotNone(self.request_record.received_at)



@override_settings(SECURE_SSL_REDIRECT=False)
class ConcurrentTaskTransitionTests(TransactionTestCase):
    """Conflicting task updates must serialize into one valid state transition."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.volunteer_user = User.objects.create_user(
            username="concurrent_task_volunteer",
            email="concurrent-task-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
            is_verified=True,
        )
        refugee = User.objects.create_user(
            username="concurrent_task_refugee",
            email="concurrent-task-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        organization = Organization.objects.create(
            name="Concurrent Task Organization",
            title="Concurrent Task Organization",
            about="Concurrency test",
        )
        service = Service.objects.create(
            name="Concurrent Task Service",
            description="Concurrency test",
            icon="food",
            service_type="food",
        )
        request_record = ServiceRequest.objects.create(
            refugee=refugee.refugee_profile,
            service=service,
            organization=organization,
            family_members=1,
            description="Concurrent task transition",
            location="Test location",
            status="approved",
        )
        volunteer = self.volunteer_user.volunteer_profile
        volunteer.organization = organization
        volunteer.profile_completed = True
        volunteer.save(update_fields=["organization", "profile_completed"])
        self.task = Task.objects.create(
            service_request_id=request_record,
            volunteer_id=volunteer,
            title="Concurrent task",
            instructions="Transition exactly once",
            status="pending",
        )
        self.url = f"/api/requests/volunteer/tasks/{self.task.id}/update/"
        self.access_token = str(
            RefreshToken.for_user(self.volunteer_user).access_token
        )

    def test_completed_and_failed_updates_cannot_both_win(self):
        if connection.vendor != "postgresql":
            self.skipTest(
                "This row-lock concurrency regression requires PostgreSQL."
            )

        barrier = threading.Barrier(2)
        results = []
        errors = []
        updates = [
            {"status": "completed"},
            {"status": "failed", "rejection_reason": "Delivery could not be made"},
        ]

        def submit_update(payload):
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.access_token}"
                )
                barrier.wait(timeout=10)
                response = client.patch(
                    self.url,
                    payload,
                    format="json",
                    secure=True,
                )
                results.append((response.status_code, response.data))
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connections.close_all()

        workers = [
            threading.Thread(target=submit_update, args=(payload,), daemon=True)
            for payload in updates
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)

        self.assertFalse(
            any(worker.is_alive() for worker in workers),
            "Concurrent task updates did not finish within the timeout.",
        )
        self.assertEqual(errors, [], f"Worker request failed: {errors}")
        self.assertEqual(
            sorted(status_code for status_code, _ in results),
            [200, 400],
        )
        self.assertTrue(
            any(
                data.get("error") == "Only pending tasks can be updated"
                for status_code, data in results
                if status_code == 400
            )
        )

        self.task.refresh_from_db()
        self.assertIn(self.task.status, {"completed", "failed"})
        if self.task.status == "completed":
            self.assertEqual(self.task.rejection_reason, "")
        else:
            self.assertEqual(
                self.task.rejection_reason,
                "Delivery could not be made",
            )



@override_settings(SECURE_SSL_REDIRECT=False)
class ConcurrentOrganizationRequestActionTests(TransactionTestCase):
    """Organization actions on one request must serialize without duplicate effects."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.org_user = User.objects.create_user(
            username="concurrent_org_owner",
            email="concurrent-org-owner@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.organization = Organization.objects.create(
            name="Concurrent Action Organization",
            title="Concurrent Action Organization",
            about="Concurrency test",
            user=self.org_user,
        )
        self.refugee_user = User.objects.create_user(
            username="concurrent_action_refugee",
            email="concurrent-action-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
            is_verified=True,
        )
        service = Service.objects.create(
            name="Concurrent Action Service",
            description="Concurrency test",
            icon="food",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=self.refugee_user.refugee_profile,
            service=service,
            organization=self.organization,
            family_members=1,
            description="Concurrent organization action",
            location="Test location",
            status="pending",
        )
        self.org_token = str(RefreshToken.for_user(self.org_user).access_token)
        self.refugee_token = str(
            RefreshToken.for_user(self.refugee_user).access_token
        )
        self.approve_url = (
            f"/api/requests/org/requests/{self.request_record.id}/approve/"
        )
        self.reject_url = (
            f"/api/requests/org/requests/{self.request_record.id}/reject/"
        )

    def _run_concurrently(self, requests):
        if connection.vendor != "postgresql":
            self.skipTest(
                "This row-lock concurrency regression requires PostgreSQL."
            )

        barrier = threading.Barrier(len(requests))
        results = []
        errors = []

        def submit(name, method, url, payload, token):
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
                barrier.wait(timeout=10)
                if method == "post":
                    response = client.post(
                        url, payload, format="json", secure=True
                    )
                elif method == "patch":
                    response = client.patch(
                        url, payload, format="json", secure=True
                    )
                else:
                    raise AssertionError(f"Unsupported test method: {method}")
                results.append((name, response.status_code, response.data))
            except Exception as exc:
                errors.append(f"{name}: {exc!r}")
            finally:
                connections.close_all()

        workers = [
            threading.Thread(
                target=submit,
                args=(name, method, url, payload, token),
                daemon=True,
            )
            for name, method, url, payload, token in requests
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=20)

        self.assertFalse(
            any(worker.is_alive() for worker in workers),
            "Concurrent organization requests did not finish within timeout.",
        )
        self.assertEqual(errors, [], f"Worker request failed: {errors}")
        self.assertEqual(len(results), len(requests))
        return {name: (status_code, data) for name, status_code, data in results}

    def test_simultaneous_approve_and_reject_allow_only_one_decision(self):
        results = self._run_concurrently([
            ("approve", "post", self.approve_url, {}, self.org_token),
            (
                "reject",
                "post",
                self.reject_url,
                {"rejection_reason": "Eligibility criteria not met"},
                self.org_token,
            ),
        ])

        self.assertEqual(
            sorted(status for status, _ in results.values()),
            [200, 400],
        )
        self.assertEqual(
            sum(status == 200 for status, _ in results.values()), 1
        )
        self.request_record.refresh_from_db()
        self.assertIn(self.request_record.status, {"approved", "rejected"})
        self.assertEqual(
            Notification.objects.filter(
                user=self.refugee_user,
                notification_type=self.request_record.status,
            ).count(),
            1,
        )
        self.assertEqual(
            Notification.objects.filter(user=self.refugee_user).count(), 1
        )
        if self.request_record.status == "approved":
            self.assertIsNotNone(self.request_record.approved_at)
            self.assertFalse(self.request_record.rejection_reason)
        else:
            self.assertTrue(self.request_record.rejection_reason)
            self.assertIsNone(self.request_record.approved_at)

    def test_two_simultaneous_approvals_create_one_notification(self):
        results = self._run_concurrently([
            ("approve_a", "post", self.approve_url, {}, self.org_token),
            ("approve_b", "post", self.approve_url, {}, self.org_token),
        ])

        self.assertEqual(
            sorted(status for status, _ in results.values()),
            [200, 400],
        )
        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "approved")
        self.assertIsNotNone(self.request_record.approved_at)
        self.assertEqual(
            Notification.objects.filter(
                user=self.refugee_user,
                notification_type="approved",
            ).count(),
            1,
        )

    def test_two_simultaneous_rejections_create_one_notification(self):
        results = self._run_concurrently([
            (
                "reject_a",
                "post",
                self.reject_url,
                {"rejection_reason": "Reason A"},
                self.org_token,
            ),
            (
                "reject_b",
                "post",
                self.reject_url,
                {"rejection_reason": "Reason B"},
                self.org_token,
            ),
        ])

        self.assertEqual(
            sorted(status for status, _ in results.values()),
            [200, 400],
        )
        self.request_record.refresh_from_db()
        self.assertEqual(self.request_record.status, "rejected")
        self.assertIn(self.request_record.rejection_reason, {"Reason A", "Reason B"})
        self.assertIsNone(self.request_record.approved_at)
        self.assertEqual(
            Notification.objects.filter(
                user=self.refugee_user,
                notification_type="rejected",
            ).count(),
            1,
        )

    def test_approval_racing_with_qr_handover_has_consistent_outcome(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        volunteer_user = User.objects.create_user(
            username="approval_race_volunteer",
            email="approval-race-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        volunteer = volunteer_user.volunteer_profile
        volunteer.organization = self.organization
        volunteer.qr_code = "approval-race-qr"
        volunteer.profile_completed = True
        volunteer.save(
            update_fields=["organization", "qr_code", "profile_completed"]
        )
        Task.objects.create(
            service_request_id=self.request_record,
            volunteer_id=volunteer,
            title="Completed delivery",
            instructions="Ready for refugee handover",
            status="completed",
        )
        refugee_token = str(
            RefreshToken.for_user(self.refugee_user).access_token
        )
        scan_url = (
            f"/api/requests/{self.request_record.id}/scan-qr/"
        )

        results = self._run_concurrently([
            ("approve", "post", self.approve_url, {}, self.org_token),
            (
                "scan",
                "post",
                scan_url,
                {"qr_code": "approval-race-qr"},
                refugee_token,
            ),
        ])

        approve_status, _ = results["approve"]
        scan_status, scan_data = results["scan"]
        self.assertEqual(approve_status, 200)
        self.assertIn(scan_status, {200, 400})
        if scan_status == 400:
            self.assertEqual(scan_data.get("error"), "Request is not approved")

        self.request_record.refresh_from_db()
        self.assertEqual(
            self.request_record.status,
            "completed" if scan_status == 200 else "approved",
        )
        if scan_status == 200:
            self.assertIsNotNone(self.request_record.received_at)
        else:
            self.assertIsNone(self.request_record.received_at)
        self.assertEqual(
            Notification.objects.filter(
                user=self.refugee_user,
                notification_type="approved",
            ).count(),
            1,
        )


@override_settings(SECURE_SSL_REDIRECT=False)
class TaskUpdateVolunteerTransferRaceTests(TransactionTestCase):
    """Task updates must revalidate volunteer membership after row-lock waits."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.old_org_user = User.objects.create_user(
            username="task_update_old_org",
            email="task-update-old-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.old_org = Organization.objects.create(
            name="Task Update Old Organization",
            title="Task Update Old Organization",
            about="Organization before transfer",
            user=self.old_org_user,
        )
        self.new_org_user = User.objects.create_user(
            username="task_update_new_org",
            email="task-update-new-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.new_org = Organization.objects.create(
            name="Task Update New Organization",
            title="Task Update New Organization",
            about="Organization receiving transfer",
            user=self.new_org_user,
        )

        self.volunteer_user = User.objects.create_user(
            username="task_update_volunteer",
            email="task-update-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = self.volunteer_user.volunteer_profile
        self.volunteer.organization = self.old_org
        self.volunteer.full_name = "Task Update Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.verification_pin = "4321"
        self.volunteer.qr_code = "task-update-old-qr"
        self.volunteer.save(
            update_fields=[
                "organization",
                "full_name",
                "profile_completed",
                "verification_pin",
                "qr_code",
                "updated_at",
            ]
        )

        refugee_user = User.objects.create_user(
            username="task_update_refugee",
            email="task-update-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Task Update Race Service",
            description="Concurrent task update and volunteer transfer",
            icon="food",
            service_type="food",
        )
        request_record = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.old_org,
            family_members=1,
            description="Task update racing with volunteer transfer",
            location="Test location",
            status="approved",
        )
        self.task = Task.objects.create(
            service_request_id=request_record,
            volunteer_id=self.volunteer,
            title="Task update race regression",
            instructions="Must not update after transfer",
            status="pending",
        )
        self.application = VolunteerApplication.objects.create(
            user=self.volunteer_user,
            organization=self.new_org,
            phone_number="123456789",
            why_volunteer="I want to support the receiving organization.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )

        self.old_org_token = str(
            RefreshToken.for_user(self.old_org_user).access_token
        )
        self.new_org_token = str(
            RefreshToken.for_user(self.new_org_user).access_token
        )
        self.task_update_url = (
            f"/api/requests/volunteer/tasks/{self.task.pk}/update/"
        )

    def test_task_update_waits_for_transfer_then_rejects_old_tenant(self):
        if connection.vendor != "postgresql":
            self.skipTest("This row-lock race regression requires PostgreSQL.")

        profile_save_paused = threading.Event()
        release_profile_save = threading.Event()
        update_started = threading.Event()
        update_finished = threading.Event()
        worker_backend_pid = {}
        results = {}
        errors = []

        original_profile_save = VolunteerProfile.save

        def pause_transfer_save(profile, *args, **kwargs):
            if (
                profile.pk == self.volunteer.pk
                and profile.organization_id == self.new_org.pk
                and not profile.profile_completed
            ):
                # The approval signal has acquired the profile row lock.
                profile_save_paused.set()
                if not release_profile_save.wait(timeout=10):
                    raise TimeoutError(
                        "Timed out waiting to release volunteer profile row lock"
                    )
            return original_profile_save(profile, *args, **kwargs)

        def approve_transfer():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.new_org_token}"
                )
                response = client.patch(
                    f"/api/organizations/applications/{self.application.pk}/update-status/",
                    {"status": "approved"},
                    format="json",
                    secure=True,
                )
                results["approval"] = response.status_code
            except Exception as exc:
                errors.append(f"approval worker: {exc!r}")
            finally:
                connections.close_all()

        def update_task_from_old_tenant():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                db = connections["default"]
                db.ensure_connection()
                worker_backend_pid["pid"] = db.connection.get_backend_pid()

                client = APIClient()
                client.force_authenticate(user=self.volunteer_user)
                update_started.set()
                response = client.patch(
                    self.task_update_url,
                    {"status": "completed"},
                    format="json",
                    secure=True,
                )
                results["update"] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"task update worker: {exc!r}")
            finally:
                update_finished.set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_transfer,
            daemon=True,
        )
        update_thread = threading.Thread(
            target=update_task_from_old_tenant,
            daemon=True,
        )

        with (
            patch.object(VolunteerProfile, "save", new=pause_transfer_save),
            patch("accounts.signals.send_verification_pin"),
        ):
            approval_thread.start()
            try:
                self.assertTrue(
                    profile_save_paused.wait(timeout=10),
                    "Transfer approval did not reach its locked profile update.",
                )

                update_thread.start()
                self.assertTrue(
                    update_started.wait(timeout=10),
                    "The task-update worker did not start.",
                )

                deadline = time.monotonic() + 8
                waited_on_profile_lock = False
                last_activity = None
                while time.monotonic() < deadline:
                    if update_finished.is_set():
                        break
                    pid = worker_backend_pid.get("pid")
                    if pid is not None:
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                SELECT state, wait_event_type, wait_event, query
                                FROM pg_stat_activity
                                WHERE pid = %s
                                """,
                                [pid],
                            )
                            last_activity = cursor.fetchone()
                        if (
                            last_activity
                            and last_activity[1] == "Lock"
                            and "accounts_volunteerprofile" in last_activity[3].lower()
                        ):
                            waited_on_profile_lock = True
                            break
                    time.sleep(0.01)

                self.assertTrue(
                    waited_on_profile_lock,
                    "Task update did not wait on volunteer profile lock; "
                    f"finished={update_finished.is_set()}, results={results}, "
                    f"errors={errors}, pid={worker_backend_pid.get('pid')}, "
                    f"last_activity={last_activity!r}",
                )
            finally:
                release_profile_save.set()
                approval_thread.join(timeout=20)
                if update_thread.ident is not None:
                    update_thread.join(timeout=20)

        self.assertFalse(approval_thread.is_alive())
        self.assertFalse(update_thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"], 200)
        self.assertEqual(results["update"][0], 404)

        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.organization, self.new_org)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)
        self.assertEqual(self.task.status, "pending")
        self.assertIsNone(self.task.rejection_reason)

    def test_task_read_endpoints_wait_for_transfer_before_authorizing(self):
        if connection.vendor != "postgresql":
            self.skipTest("This row-lock race regression requires PostgreSQL.")

        endpoints = {
            "task_detail": self.task_update_url,
            "task_list": "/api/requests/volunteer/tasks/",
            "volunteer_home": "/api/requests/volunteer/home/",
        }
        transfer_lock_acquired = threading.Event()
        release_transfer = threading.Event()
        started = {name: threading.Event() for name in endpoints}
        finished = {name: threading.Event() for name in endpoints}
        worker_pids = {}
        results = {}
        errors = []

        original_profile_save = VolunteerProfile.save

        def pause_transfer_save(profile, *args, **kwargs):
            if (
                profile.pk == self.volunteer.pk
                and profile.organization_id == self.new_org.pk
                and not profile.profile_completed
            ):
                transfer_lock_acquired.set()
                if not release_transfer.wait(timeout=10):
                    raise TimeoutError(
                        "Timed out waiting to release volunteer profile row lock"
                    )
            return original_profile_save(profile, *args, **kwargs)

        def approve_transfer():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.new_org_token}"
                )
                response = client.patch(
                    f"/api/organizations/applications/{self.application.pk}/update-status/",
                    {"status": "approved"},
                    format="json",
                    secure=True,
                )
                results["approval"] = response.status_code
            except Exception as exc:
                errors.append(f"approval worker: {exc!r}")
            finally:
                connections.close_all()

        def read_task_endpoint(name, url):
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                db = connections["default"]
                db.ensure_connection()
                worker_pids[name] = db.connection.get_backend_pid()

                client = APIClient()
                client.force_authenticate(user=self.volunteer_user)
                started[name].set()
                response = client.get(url, secure=True)
                results[name] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"{name} worker: {exc!r}")
            finally:
                finished[name].set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_transfer,
            daemon=True,
        )
        read_threads = {
            name: threading.Thread(
                target=read_task_endpoint,
                args=(name, url),
                daemon=True,
            )
            for name, url in endpoints.items()
        }

        with (
            patch.object(VolunteerProfile, "save", new=pause_transfer_save),
            patch("accounts.signals.send_verification_pin"),
        ):
            approval_thread.start()
            try:
                self.assertTrue(
                    transfer_lock_acquired.wait(timeout=10),
                    "Transfer approval did not acquire the volunteer profile lock.",
                )

                for thread in read_threads.values():
                    thread.start()
                for name in endpoints:
                    self.assertTrue(
                        started[name].wait(timeout=10),
                        f"{name} read worker did not start.",
                    )

                deadline = time.monotonic() + 8
                waiting_on_profile_lock = set()
                last_activity = []
                while time.monotonic() < deadline:
                    if any(event.is_set() for event in finished.values()):
                        break

                    pids = list(worker_pids.values())
                    if len(pids) == len(endpoints):
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                SELECT pid, wait_event_type, query
                                FROM pg_stat_activity
                                WHERE pid = ANY(%s)
                                """,
                                [pids],
                            )
                            last_activity = cursor.fetchall()

                        waiting_pids = {
                            row[0]
                            for row in last_activity
                            if row[1] == "Lock"
                            and "accounts_volunteerprofile" in row[2].lower()
                        }
                        waiting_on_profile_lock = {
                            name
                            for name, pid in worker_pids.items()
                            if pid in waiting_pids
                        }
                        if waiting_on_profile_lock == set(endpoints):
                            break
                    time.sleep(0.01)

                self.assertEqual(
                    waiting_on_profile_lock,
                    set(endpoints),
                    "Every volunteer task read must wait on the profile lock; "
                    f"finished={sorted(name for name, event in finished.items() if event.is_set())}, "
                    f"results={results}, errors={errors}, "
                    f"pids={worker_pids}, activity={last_activity!r}",
                )
            finally:
                release_transfer.set()
                approval_thread.join(timeout=20)
                for thread in read_threads.values():
                    if thread.ident is not None:
                        thread.join(timeout=20)

        self.assertFalse(approval_thread.is_alive())
        self.assertTrue(
            all(not thread.is_alive() for thread in read_threads.values())
        )
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"], 200)

        # The real approval signal transfers the volunteer and clears the
        # verification state. Every old-tenant read must be denied afterwards.
        for name in endpoints:
            self.assertEqual(results[name][0], 403, (name, results[name]))

        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.organization, self.new_org)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)
        self.assertEqual(self.task.status, "pending")
