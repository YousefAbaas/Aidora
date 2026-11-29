import threading
import time
from unittest.mock import patch

from django.db import IntegrityError, connection, connections
from django.test import TestCase, TransactionTestCase, override_settings

from .models import Organization, OrganizationService, Service
from accounts.models import Notification, User, VolunteerApplication, VolunteerProfile
from rest_framework.test import APIClient
from service_requests.models import ServiceRequest, Task


class OrganizationModelTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name="Test Organization",
            title="Test Organization Title",
            about="Test organization description.",
        )

        self.service = Service.objects.create(
            name="Test Health Service",
            description="Test health service.",
            icon="health",
            service_type="health",
        )

    def test_organization_is_created_correctly(self):
        self.assertEqual(self.organization.name, "Test Organization")
        self.assertEqual(
            str(self.organization),
            "Test Organization",
        )

    def test_service_can_be_linked_to_organization(self):
        organization_service = OrganizationService.objects.create(
            organization=self.organization,
            service=self.service,
        )

        self.assertEqual(
            organization_service.organization,
            self.organization,
        )
        self.assertEqual(
            organization_service.service,
            self.service,
        )

    def test_duplicate_organization_service_is_rejected(self):
        OrganizationService.objects.create(
            organization=self.organization,
            service=self.service,
        )

        with self.assertRaises(IntegrityError):
            OrganizationService.objects.create(
                organization=self.organization,
                service=self.service,
            )

@override_settings(SECURE_SSL_REDIRECT=False)
class OrganizationTaskHistoryPrivacyTests(TestCase):
    """Historical tasks must not expose a volunteer's new-tenant profile."""

    def setUp(self):
        self.client = APIClient()
        self.old_org_user = User.objects.create_user(
            username="history_old_org",
            email="history-old-org@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.old_org = Organization.objects.create(
            name="History Old Organization",
            title="History Old Organization",
            about="Former task owner",
            user=self.old_org_user,
        )
        self.new_org_user = User.objects.create_user(
            username="history_new_org",
            email="history-new-org@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.new_org = Organization.objects.create(
            name="History New Organization",
            title="History New Organization",
            about="Current volunteer organization",
            user=self.new_org_user,
        )
        self.refugee_user = User.objects.create_user(
            username="history_refugee",
            email="history-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        self.service = Service.objects.create(
            name="History Privacy Service",
            description="Historical task privacy test",
            icon="test",
            service_type="food",
        )
        self.service_request = ServiceRequest.objects.create(
            refugee=self.refugee_user.refugee_profile,
            service=self.service,
            organization=self.old_org,
            family_members=1,
            description="Historical request owned by old organization",
            location="Old tenant location",
            status="completed",
        )

        self.moved_user = User.objects.create_user(
            username="history_moved_volunteer",
            email="history-moved-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.moved_volunteer = self.moved_user.volunteer_profile
        self.moved_volunteer.full_name = "Private New Tenant Name"
        self.moved_volunteer.current_city = "Private New Tenant City"
        self.moved_volunteer.organization = self.new_org
        self.moved_volunteer.profile_completed = True
        self.moved_volunteer.save()

        self.current_user = User.objects.create_user(
            username="history_current_volunteer",
            email="history-current-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.current_volunteer = self.current_user.volunteer_profile
        self.current_volunteer.full_name = "Current Tenant Volunteer"
        self.current_volunteer.current_city = "Current Tenant City"
        self.current_volunteer.organization = self.old_org
        self.current_volunteer.profile_completed = True
        self.current_volunteer.save()

        self.moved_task = Task.objects.create(
            service_request_id=self.service_request,
            volunteer_id=self.moved_volunteer,
            title="Historical task with transferred volunteer",
            instructions="Historical assignment",
            status="completed",
        )
        self.current_task = Task.objects.create(
            service_request_id=self.service_request,
            volunteer_id=self.current_volunteer,
            title="Task with current volunteer",
            instructions="Current assignment",
            status="completed",
        )
        self.client.force_authenticate(user=self.old_org_user)

    def test_task_list_hides_profile_details_for_volunteer_now_in_another_tenant(self):
        response = self.client.get("/api/organizations/tasks/")
        self.assertEqual(response.status_code, 200)

        tasks = {item["id"]: item for item in response.data["tasks"]}
        moved = tasks[self.moved_task.pk]
        current = tasks[self.current_task.pk]

        self.assertIsNone(moved["volunteer_full_name"])
        self.assertNotIn("Private New Tenant Name", str(moved))
        self.assertEqual(current["volunteer_full_name"], "Current Tenant Volunteer")

    def test_dashboard_hides_profile_details_for_historical_transferred_volunteer(self):
        response = self.client.get("/api/organizations/dashboard/")
        self.assertEqual(response.status_code, 200)

        tasks = {item["id"]: item for item in response.data["tasks"]}
        moved = tasks[self.moved_task.pk]
        current = tasks[self.current_task.pk]

        self.assertIsNone(moved["volunteer_id"])
        self.assertIsNone(moved["full_name"])
        self.assertIsNone(moved["current_city"])
        self.assertNotIn("Private New Tenant Name", str(moved))
        self.assertNotIn("Private New Tenant City", str(moved))
        self.assertEqual(current["full_name"], "Current Tenant Volunteer")
        self.assertEqual(current["current_city"], "Current Tenant City")


@override_settings(SECURE_SSL_REDIRECT=False)
class TaskReportOrganizationAuthorizationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.organization_user = User.objects.create_user(
            username="org_a_user",
            email="org-a@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.other_organization_user = User.objects.create_user(
            username="org_b_user",
            email="org-b@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.organization = Organization.objects.create(
            name="Task Report Org A",
            title="Task Report Org A",
            about="Organization A",
            user=self.organization_user,
        )
        self.other_organization = Organization.objects.create(
            name="Task Report Org B",
            title="Task Report Org B",
            about="Organization B",
            user=self.other_organization_user,
        )

        refugee_user = User.objects.create_user(
            username="task_refugee",
            email="task-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        volunteer_user = User.objects.create_user(
            username="task_volunteer",
            email="task-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = volunteer_user.volunteer_profile
        self.volunteer.organization = self.organization
        self.volunteer.full_name = "Test Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.save()

        service = Service.objects.create(
            name="Task Report Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        service_request = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.organization,
            family_members=1,
            description="Test request",
            location="Test location",
            status="completed",
        )
        self.task = Task.objects.create(
            service_request_id=service_request,
            volunteer_id=self.volunteer,
            title="Completed task",
            instructions="Test instructions",
            status="completed",
        )
        self.url = f"/api/organizations/tasks/{self.task.id}/report/"

    def test_other_organization_cannot_read_task_report(self):
        self.client.force_authenticate(user=self.other_organization_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)

    def test_other_organization_cannot_change_volunteer_points(self):
        original_points = self.volunteer.points
        self.client.force_authenticate(user=self.other_organization_user)
        response = self.client.patch(self.url, {"points": 999}, format="json")

        self.assertEqual(response.status_code, 404)
        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.points, original_points)
        self.assertFalse(self.task.report_reviewed)

    def test_owning_organization_can_read_and_review_task_report(self):
        self.client.force_authenticate(user=self.organization_user)
        read_response = self.client.get(self.url)
        self.assertEqual(read_response.status_code, 200)

        patch_response = self.client.patch(
            self.url, {"points": 12}, format="json"
        )
        self.assertEqual(patch_response.status_code, 200)
        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.points, 12)
        self.assertTrue(self.task.report_reviewed)

    def test_previous_organization_cannot_read_or_score_after_reverification_elsewhere(self):
        self.volunteer.organization = self.other_organization
        self.volunteer.profile_completed = True
        self.volunteer.save(update_fields=["organization", "profile_completed"])
        self.client.force_authenticate(user=self.organization_user)

        original_points = self.volunteer.points
        read_response = self.client.get(self.url)
        patch_response = self.client.patch(
            self.url,
            {"points": 999},
            format="json",
        )

        self.assertEqual(read_response.status_code, 404)
        self.assertEqual(patch_response.status_code, 404)
        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.points, original_points)
        self.assertFalse(self.task.report_reviewed)


@override_settings(SECURE_SSL_REDIRECT=False)
class TaskReportVolunteerTransferRaceTests(TransactionTestCase):
    """Report scoring must re-check tenant membership after a transfer lock wait."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.old_org_user = User.objects.create_user(
            username="task_report_old_org",
            email="task-report-old-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.old_org = Organization.objects.create(
            name="Task Report Old Organization",
            title="Task Report Old Organization",
            about="Organization currently owning the task",
            user=self.old_org_user,
        )
        self.new_org_user = User.objects.create_user(
            username="task_report_new_org",
            email="task-report-new-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.new_org = Organization.objects.create(
            name="Task Report New Organization",
            title="Task Report New Organization",
            about="Organization receiving the volunteer",
            user=self.new_org_user,
        )

        self.volunteer_user = User.objects.create_user(
            username="task_report_volunteer",
            email="task-report-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = self.volunteer_user.volunteer_profile
        self.volunteer.organization = self.old_org
        self.volunteer.full_name = "Task Report Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.points = 17
        self.volunteer.verification_pin = "4321"
        self.volunteer.qr_code = "task-report-old-qr"
        self.volunteer.save(
            update_fields=[
                "organization",
                "full_name",
                "profile_completed",
                "points",
                "verification_pin",
                "qr_code",
                "updated_at",
            ]
        )

        refugee_user = User.objects.create_user(
            username="task_report_refugee",
            email="task-report-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Task Report Transfer Service",
            description="Concurrent report scoring and volunteer transfer",
            icon="food",
            service_type="food",
        )
        service_request = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.old_org,
            family_members=1,
            description="Completed task report during transfer",
            location="Test location",
            status="completed",
        )
        self.task = Task.objects.create(
            service_request_id=service_request,
            volunteer_id=self.volunteer,
            title="Task report transfer race",
            instructions="Must not score after transfer",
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

        self.old_org_token = str(
            RefreshToken.for_user(self.old_org_user).access_token
        )
        self.new_org_token = str(
            RefreshToken.for_user(self.new_org_user).access_token
        )
        self.report_url = f"/api/organizations/tasks/{self.task.pk}/report/"

    def test_report_scoring_waits_for_transfer_then_returns_404_without_side_effects(self):
        if connection.vendor != "postgresql":
            self.skipTest("This row-lock race regression requires PostgreSQL.")

        profile_save_paused = threading.Event()
        release_profile_save = threading.Event()
        scoring_started = threading.Event()
        scoring_finished = threading.Event()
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
                # The approval signal has acquired the volunteer profile lock.
                profile_save_paused.set()
                if not release_profile_save.wait(timeout=10):
                    raise TimeoutError(
                        "Timed out waiting to release volunteer profile row lock"
                    )
            return original_profile_save(profile, *args, **kwargs)

        def approve_transfer():
            connections.close_all()
            try:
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

        def score_report_from_old_tenant():
            connections.close_all()
            try:
                db = connections["default"]
                db.ensure_connection()
                worker_backend_pid["pid"] = db.connection.get_backend_pid()

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.old_org_token}"
                )
                scoring_started.set()
                response = client.patch(
                    self.report_url,
                    {"points": 999},
                    format="json",
                    secure=True,
                )
                results["scoring"] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"report scoring worker: {exc!r}")
            finally:
                scoring_finished.set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_transfer,
            daemon=True,
        )
        scoring_thread = threading.Thread(
            target=score_report_from_old_tenant,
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

                scoring_thread.start()
                self.assertTrue(
                    scoring_started.wait(timeout=10),
                    "The report-scoring worker did not start.",
                )

                deadline = time.monotonic() + 8
                waited_on_profile_lock = False
                last_activity = None
                while time.monotonic() < deadline:
                    if scoring_finished.is_set():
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
                    "Report scoring did not wait on volunteer profile lock; "
                    f"finished={scoring_finished.is_set()}, results={results}, "
                    f"errors={errors}, pid={worker_backend_pid.get('pid')}, "
                    f"last_activity={last_activity!r}",
                )
            finally:
                release_profile_save.set()
                approval_thread.join(timeout=20)
                if scoring_thread.ident is not None:
                    scoring_thread.join(timeout=20)

        self.assertFalse(approval_thread.is_alive())
        self.assertFalse(scoring_thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"], 200)
        self.assertEqual(results["scoring"][0], 404)

        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.organization, self.new_org)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)
        self.assertEqual(self.volunteer.points, 17)
        self.assertFalse(self.task.report_reviewed)


@override_settings(SECURE_SSL_REDIRECT=False)
class TaskReportScoringValidationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.organization_user = User.objects.create_user(
            username="scoring_org",
            email="scoring-org@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.organization = Organization.objects.create(
            name="Scoring Test Org",
            title="Scoring Test Org",
            about="Scoring tests",
            user=self.organization_user,
        )
        refugee_user = User.objects.create_user(
            username="scoring_refugee",
            email="scoring-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        volunteer_user = User.objects.create_user(
            username="scoring_volunteer",
            email="scoring-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = volunteer_user.volunteer_profile
        self.volunteer.organization = self.organization
        self.volunteer.full_name = "Scoring Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.save()
        service = Service.objects.create(
            name="Scoring Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        service_request = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.organization,
            family_members=1,
            description="Test request",
            location="Test location",
            status="completed",
        )
        task = Task.objects.create(
            service_request_id=service_request,
            volunteer_id=self.volunteer,
            title="Completed task",
            instructions="Test instructions",
            status="completed",
        )
        self.url = f"/api/organizations/tasks/{task.id}/report/"
        self.client.force_authenticate(user=self.organization_user)

    def test_rejects_negative_points(self):
        response = self.client.patch(self.url, {"points": -1}, format="json")
        self.assertEqual(response.status_code, 400)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 0)

    def test_rejects_points_above_ui_limit(self):
        response = self.client.patch(self.url, {"points": 10001}, format="json")
        self.assertEqual(response.status_code, 400)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 0)

    def test_rejects_boolean_as_integer_points(self):
        response = self.client.patch(self.url, {"points": True}, format="json")
        self.assertEqual(response.status_code, 400)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 0)

    def test_unverified_volunteer_cannot_be_scored(self):
        self.volunteer.profile_completed = False
        self.volunteer.save(update_fields=["profile_completed"])

        response = self.client.patch(
            self.url, {"points": 50}, format="json"
        )

        self.assertEqual(response.status_code, 404)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 0)

    def test_accepts_maximum_allowed_points_and_prevents_second_review(self):
        response = self.client.patch(
            self.url, {"points": 10000}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 10000)

        second = self.client.patch(
            self.url, {"points": 10}, format="json"
        )
        self.assertEqual(second.status_code, 400)
        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.points, 10000)


@override_settings(SECURE_SSL_REDIRECT=False)
class TaskAssignmentVolunteerVerificationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.organization_user = User.objects.create_user(
            username="assign_org",
            email="assign-org@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.organization = Organization.objects.create(
            name="Assignment Verification Org",
            title="Assignment Verification Org",
            about="Assignment verification tests",
            user=self.organization_user,
        )
        volunteer_user = User.objects.create_user(
            username="unverified_assign_volunteer",
            email="unverified-assign-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = volunteer_user.volunteer_profile
        self.volunteer.organization = self.organization
        self.volunteer.profile_completed = False
        self.volunteer.save(update_fields=["organization", "profile_completed"])

        refugee = User.objects.create_user(
            username="assign_refugee",
            email="assign-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Assignment Service",
            description="Test service",
            icon="test",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=refugee.refugee_profile,
            service=service,
            organization=self.organization,
            family_members=1,
            description="Request for task assignment",
            location="Test location",
            status="approved",
        )
        self.client.force_authenticate(user=self.organization_user)

    def test_unverified_volunteer_is_not_in_assignment_list(self):
        response = self.client.get("/api/organizations/assign-task/")
        self.assertEqual(response.status_code, 200)
        listed_ids = [v["id"] for v in response.data["volunteers"]]
        self.assertNotIn(self.volunteer.id, listed_ids)

    def test_unverified_volunteer_cannot_be_assigned_through_list_endpoint(self):
        response = self.client.post(
            "/api/organizations/assign-task/",
            {
                "service_request_id": self.request_record.id,
                "volunteer_id": self.volunteer.id,
                "title": "Test task",
                "instructions": "Test instructions",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            Task.objects.filter(service_request_id=self.request_record).exists()
        )

    def test_unverified_volunteer_cannot_be_assigned_through_single_request_endpoint(self):
        response = self.client.post(
            f"/api/organizations/assign-task/{self.request_record.id}/",
            {
                "volunteer_id": self.volunteer.id,
                "title": "Test task",
                "instructions": "Test instructions",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(
            Task.objects.filter(service_request_id=self.request_record).exists()
        )


@override_settings(SECURE_SSL_REDIRECT=False)
class ApplicationApprovalResetsVolunteerVerificationTests(TestCase):
    def test_new_organization_approval_requires_a_fresh_pin(self):
        from datetime import timedelta
        from unittest.mock import patch
        from django.utils import timezone

        self.client = APIClient()
        organization_user = User.objects.create_user(
            username="fresh_pin_org",
            email="fresh-pin-org@example.com",
            password="TestPassword123!",
            role="organization",
        )
        new_organization = Organization.objects.create(
            name="New Approval Organization",
            title="New Approval Organization",
            about="Fresh PIN approval test",
            user=organization_user,
        )
        old_organization = Organization.objects.create(
            name="Previous Organization",
            title="Previous Organization",
            about="Previously verified organization",
        )
        volunteer_user = User.objects.create_user(
            username="previously_verified_volunteer",
            email="previously-verified-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        profile = volunteer_user.volunteer_profile
        profile.organization = old_organization
        profile.profile_completed = True
        profile.verification_pin = "4321"
        profile.pin_expires_at = timezone.now() + timedelta(minutes=10)
        profile.qr_code = "old-organization-qr"
        profile.save()

        application = VolunteerApplication.objects.create(
            user=volunteer_user,
            organization=new_organization,
            phone_number="123456789",
            why_volunteer="I want to help.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
            is_verified=True,
        )
        self.client.force_authenticate(user=organization_user)

        with patch("accounts.utils.send_aidora_email") as send_email:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.patch(
                    f"/api/organizations/applications/{application.id}/update-status/",
                    {"status": "approved"},
                    format="json",
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(send_email.call_count, 1)

        application.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual(application.status, "approved")
        self.assertFalse(application.is_verified)
        self.assertEqual(profile.organization, new_organization)
        self.assertFalse(profile.profile_completed)
        self.assertNotEqual(profile.verification_pin, "4321")
        self.assertIsNotNone(profile.pin_expires_at)
        self.assertIsNone(profile.qr_code)


@override_settings(SECURE_SSL_REDIRECT=False)
class AssignTaskListVolunteerTransferRaceTests(TransactionTestCase):
    """The list assignment endpoint must serialize against volunteer transfer."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.old_org_user = User.objects.create_user(
            username="assignment_race_old_org",
            email="assignment-race-old-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.old_org = Organization.objects.create(
            name="Assignment Race Old Organization",
            title="Assignment Race Old Organization",
            about="Organization before volunteer transfer",
            user=self.old_org_user,
        )
        self.new_org_user = User.objects.create_user(
            username="assignment_race_new_org",
            email="assignment-race-new-org@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.new_org = Organization.objects.create(
            name="Assignment Race New Organization",
            title="Assignment Race New Organization",
            about="Organization receiving volunteer transfer",
            user=self.new_org_user,
        )

        self.volunteer_user = User.objects.create_user(
            username="assignment_race_volunteer",
            email="assignment-race-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer = self.volunteer_user.volunteer_profile
        self.volunteer.organization = self.old_org
        self.volunteer.full_name = "Assignment Race Volunteer"
        self.volunteer.profile_completed = True
        self.volunteer.verification_pin = "4321"
        self.volunteer.qr_code = "assignment-race-old-qr"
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
            username="assignment_race_refugee",
            email="assignment-race-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Assignment Race Service",
            description="Concurrent assignment fixture",
            icon="food",
            service_type="food",
        )
        self.request_record = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.old_org,
            family_members=1,
            description="Assignment concurrent with volunteer transfer",
            location="Test location",
            status="approved",
        )
        self.application = VolunteerApplication.objects.create(
            user=self.volunteer_user,
            organization=self.new_org,
            phone_number="123456789",
            why_volunteer="I want to support this organization.",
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

    def test_list_assignment_waits_for_transfer_and_rechecks_volunteer_tenant(self):
        if connection.vendor != "postgresql":
            self.skipTest(
                "This row-lock race regression requires PostgreSQL."
            )

        profile_save_paused = threading.Event()
        release_profile_save = threading.Event()
        assignment_started = threading.Event()
        assignment_finished = threading.Event()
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
                # on this row before it calls save().
                profile_save_paused.set()
                if not release_profile_save.wait(timeout=10):
                    raise TimeoutError("Timed out waiting to release profile row lock")
            return original_profile_save(profile, *args, **kwargs)

        def approve_new_organization():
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

        def assign_from_list_endpoint():
            connections.close_all()
            try:
                from rest_framework.test import APIClient

                db = connections["default"]
                db.ensure_connection()
                worker_backend_pid["pid"] = db.connection.get_backend_pid()

                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION=f"Bearer {self.old_org_token}"
                )
                assignment_started.set()
                response = client.post(
                    "/api/organizations/assign-task/",
                    {
                        "service_request_id": self.request_record.pk,
                        "volunteer_id": self.volunteer.pk,
                        "title": "Race-safe assignment",
                        "instructions": "Must not use a transferred volunteer",
                    },
                    format="json",
                    secure=True,
                )
                results["assignment"] = (response.status_code, response.data)
            except Exception as exc:
                errors.append(f"assignment worker: {exc!r}")
            finally:
                assignment_finished.set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_new_organization,
            daemon=True,
        )
        assignment_thread = threading.Thread(
            target=assign_from_list_endpoint,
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
                    "The approval flow did not reach the locked profile update.",
                )

                assignment_thread.start()
                self.assertTrue(
                    assignment_started.wait(timeout=10),
                    "The assignment worker did not start.",
                )

                # Observe PostgreSQL itself to prove that the assignment query is
                # waiting on the volunteer-profile row, rather than relying on
                # timing or sleeps to infer lock behavior.
                deadline = time.monotonic() + 8
                assignment_waited_on_profile_lock = False
                while time.monotonic() < deadline:
                    if assignment_finished.is_set():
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
                            assignment_waited_on_profile_lock = True
                            break
                    time.sleep(0.01)

                self.assertTrue(
                    assignment_waited_on_profile_lock,
                    "List assignment did not wait for the in-flight volunteer transfer.",
                )
            finally:
                release_profile_save.set()
                approval_thread.join(timeout=20)
                if assignment_thread.ident is not None:
                    assignment_thread.join(timeout=20)

        self.assertFalse(approval_thread.is_alive(), "Approval worker did not finish.")
        self.assertFalse(
            assignment_thread.is_alive(),
            "Assignment worker did not finish.",
        )
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"][0], 200)
        self.assertEqual(
            results["assignment"][0],
            404,
            f"Transferred volunteer was unexpectedly assignable: {results['assignment'][1]}",
        )

        self.volunteer.refresh_from_db()
        self.assertEqual(self.volunteer.organization, self.new_org)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)
        self.assertFalse(
            Task.objects.filter(
                service_request_id=self.request_record,
            ).exists()
        )
        self.assertEqual(
            Notification.objects.filter(
                user=self.volunteer_user,
                notification_type="assigned",
            ).count(),
            0,
        )


@override_settings(SECURE_SSL_REDIRECT=False)
class OrganizationApplicationTenantIsolationTests(TestCase):
    """Volunteer application PII and decisions must remain tenant-scoped."""

    def setUp(self):
        self.org_a_user = User.objects.create_user(
            username="application_isolation_org_a",
            email="application-isolation-org-a@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.org_a = Organization.objects.create(
            name="Application Isolation Organization A",
            title="Application Isolation Organization A",
            about="Tenant A",
            user=self.org_a_user,
        )
        self.org_b_user = User.objects.create_user(
            username="application_isolation_org_b",
            email="application-isolation-org-b@example.com",
            password="TestPassword123!",
            role="organization",
        )
        self.org_b = Organization.objects.create(
            name="Application Isolation Organization B",
            title="Application Isolation Organization B",
            about="Tenant B",
            user=self.org_b_user,
        )

        self.volunteer_a_user = User.objects.create_user(
            username="application_isolation_volunteer_a",
            email="application-isolation-volunteer-a@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer_a = self.volunteer_a_user.volunteer_profile
        self.volunteer_a.full_name = "Tenant A Volunteer"
        self.volunteer_a.current_city = "City A"
        self.volunteer_a.organization = self.org_a
        self.volunteer_a.profile_completed = True
        self.volunteer_a.save(
            update_fields=[
                "full_name",
                "current_city",
                "organization",
                "profile_completed",
                "updated_at",
            ]
        )

        self.volunteer_b_user = User.objects.create_user(
            username="application_isolation_volunteer_b",
            email="application-isolation-volunteer-b@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer_b = self.volunteer_b_user.volunteer_profile
        self.volunteer_b.full_name = "Tenant B Confidential Volunteer"
        self.volunteer_b.current_city = "Private City B"
        self.volunteer_b.organization = self.org_b
        self.volunteer_b.profile_completed = True
        self.volunteer_b.verification_pin = "6789"
        self.volunteer_b.qr_code = "application-isolation-org-b-qr"
        self.volunteer_b.save(
            update_fields=[
                "full_name",
                "current_city",
                "organization",
                "profile_completed",
                "verification_pin",
                "qr_code",
                "updated_at",
            ]
        )

        self.application_a = VolunteerApplication.objects.create(
            user=self.volunteer_a_user,
            organization=self.org_a,
            phone_number="111111111",
            why_volunteer="I want to help tenant A.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )
        self.application_b = VolunteerApplication.objects.create(
            user=self.volunteer_b_user,
            organization=self.org_b,
            phone_number="222222222",
            why_volunteer="Confidential tenant B application.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.org_a_user)

    def test_application_list_exposes_only_own_tenant_pii(self):
        response = self.client.get("/api/organizations/applications/")

        self.assertEqual(response.status_code, 200)
        applications = response.data["applications"]
        returned_ids = {item["id"] for item in applications}
        returned_emails = {item["email"] for item in applications}

        self.assertEqual(returned_ids, {self.application_a.id})
        self.assertEqual(
            returned_emails,
            {self.volunteer_a_user.email},
        )
        self.assertNotIn(
            self.volunteer_b_user.email,
            returned_emails,
        )

    def test_status_filter_cannot_expand_application_tenant_scope(self):
        response = self.client.get(
            "/api/organizations/applications/?status=pending"
        )

        self.assertEqual(response.status_code, 200)
        returned_ids = {
            item["id"] for item in response.data["applications"]
        }
        self.assertEqual(returned_ids, {self.application_a.id})
        self.assertNotIn(self.application_b.id, returned_ids)

    def test_organization_cannot_approve_foreign_application_or_reset_its_profile(self):
        response = self.client.patch(
            f"/api/organizations/applications/{self.application_b.id}/update-status/",
            {"status": "approved"},
            format="json",
        )

        self.assertEqual(response.status_code, 404)

        self.application_b.refresh_from_db()
        self.volunteer_b.refresh_from_db()
        self.assertEqual(self.application_b.status, "pending")
        self.assertEqual(self.volunteer_b.organization, self.org_b)
        self.assertTrue(self.volunteer_b.profile_completed)
        self.assertEqual(self.volunteer_b.verification_pin, "6789")
        self.assertEqual(
            self.volunteer_b.qr_code,
            "application-isolation-org-b-qr",
        )


    def test_former_organization_sees_historical_application_without_current_profile_pii(self):
        # Simulate the real approval signal's tenant reassignment: the original
        # application remains owned by org A, while the live profile now belongs
        # to org B and may contain updated contact/profile details.
        self.volunteer_a.full_name = "Updated Tenant B Name"
        self.volunteer_a.current_city = "Updated Private City"
        self.volunteer_a.phone_number = "999999999"
        self.volunteer_a.organization = self.org_b
        self.volunteer_a.profile_completed = False
        self.volunteer_a.save(
            update_fields=[
                "full_name",
                "current_city",
                "phone_number",
                "organization",
                "profile_completed",
                "updated_at",
            ]
        )
        self.volunteer_a_user.email = "updated-tenant-b@example.com"
        self.volunteer_a_user.save(update_fields=["email"])

        response = self.client.get("/api/organizations/applications/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["applications"]), 1)
        application = response.data["applications"][0]
        self.assertEqual(application["id"], self.application_a.id)

        for field in (
            "full_name",
            "email",
            "profile_image",
            "age",
            "nationality",
            "current_city",
            "availability_shift",
            "available_days",
            "start_date",
            "expected_duration",
            "languages",
            "education_level",
            "previous_experience",
            "phone_number",
        ):
            self.assertIsNone(application[field], f"{field} leaked after transfer")

        # These values were submitted with the original application and remain
        # historical application data rather than the live volunteer profile.
        self.assertEqual(application["Emergency"], "111111111")
        self.assertEqual(application["why_volunteer"], "I want to help tenant A.")

    def test_new_organization_can_view_profile_after_transfer(self):
        receiving_application = VolunteerApplication.objects.create(
            user=self.volunteer_a_user,
            organization=self.org_b,
            phone_number="333333333",
            why_volunteer="I want to volunteer with organization B.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )
        self.volunteer_a.organization = self.org_b
        self.volunteer_a.profile_completed = False
        self.volunteer_a.save(
            update_fields=["organization", "profile_completed", "updated_at"]
        )

        self.client.force_authenticate(user=self.org_b_user)
        response = self.client.get("/api/organizations/applications/")

        self.assertEqual(response.status_code, 200)
        application = next(
            item for item in response.data["applications"]
            if item["id"] == receiving_application.id
        )
        self.assertEqual(application["full_name"], "Tenant A Volunteer")
        self.assertEqual(application["email"], self.volunteer_a_user.email)
        self.assertEqual(application["current_city"], "City A")


@override_settings(SECURE_SSL_REDIRECT=False)
class ReassignTaskSerializationTests(TransactionTestCase):
    """Reassignment must serialize task state and current volunteer eligibility."""

    reset_sequences = True

    def setUp(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.org_a_user = User.objects.create_user(
            username="reassign_race_org_a",
            email="reassign-race-org-a@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.org_a = Organization.objects.create(
            name="Reassign Race Organization A",
            title="Reassign Race Organization A",
            about="Original task organization",
            user=self.org_a_user,
        )
        self.org_b_user = User.objects.create_user(
            username="reassign_race_org_b",
            email="reassign-race-org-b@example.com",
            password="TestPassword123!",
            role="organization",
            is_verified=True,
        )
        self.org_b = Organization.objects.create(
            name="Reassign Race Organization B",
            title="Reassign Race Organization B",
            about="Receiving organization",
            user=self.org_b_user,
        )

        volunteer_user = User.objects.create_user(
            username="reassign_race_volunteer",
            email="reassign-race-volunteer@example.com",
            password="TestPassword123!",
            role="volunteer",
        )
        self.volunteer_user = volunteer_user
        self.volunteer = volunteer_user.volunteer_profile
        self.volunteer.full_name = "Reassignment Race Volunteer"
        self.volunteer.organization = self.org_a
        self.volunteer.profile_completed = True
        self.volunteer.verification_pin = "2468"
        self.volunteer.qr_code = "reassign-race-volunteer-qr"
        self.volunteer.save(
            update_fields=[
                "full_name",
                "organization",
                "profile_completed",
                "verification_pin",
                "qr_code",
                "updated_at",
            ]
        )

        refugee_user = User.objects.create_user(
            username="reassign_race_refugee",
            email="reassign-race-refugee@example.com",
            password="TestPassword123!",
            role="refugee",
        )
        service = Service.objects.create(
            name="Reassign Race Service",
            description="Task reassignment race fixture",
            icon="food",
            service_type="food",
        )
        request_record = ServiceRequest.objects.create(
            refugee=refugee_user.refugee_profile,
            service=service,
            organization=self.org_a,
            family_members=1,
            description="Failed task used for reassignment tests",
            location="Test location",
            status="approved",
        )
        self.task = Task.objects.create(
            service_request_id=request_record,
            volunteer_id=self.volunteer,
            title="Reassignment regression task",
            instructions="Complete the assigned service request",
            status="failed",
            rejection_reason="Original volunteer could not complete the task",
        )

        self.transfer_application = VolunteerApplication.objects.create(
            user=self.volunteer_user,
            organization=self.org_b,
            phone_number="123456789",
            why_volunteer="I want to volunteer with organization B.",
            i_commit=True,
            i_agree_terms=True,
            status="pending",
        )

        self.org_a_token = str(RefreshToken.for_user(self.org_a_user).access_token)
        self.org_b_token = str(RefreshToken.for_user(self.org_b_user).access_token)

    def _client(self, token):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def _reassign(self, token):
        return self._client(token).patch(
            f"/api/organizations/tasks/{self.task.pk}/reassign/",
            {},
            format="json",
            secure=True,
        )

    def test_failed_task_is_reopened_and_rejection_reason_is_cleared(self):
        response = self._reassign(self.org_a_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "pending")
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")
        self.assertIsNone(self.task.rejection_reason)

    def test_other_organization_cannot_reassign_task_by_guessing_its_id(self):
        response = self._reassign(self.org_b_token)

        self.assertEqual(response.status_code, 404)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "failed")
        self.assertEqual(
            self.task.rejection_reason,
            "Original volunteer could not complete the task",
        )

    def test_two_simultaneous_reassignments_allow_only_one_transition(self):
        if connection.vendor != "postgresql":
            self.skipTest("This row-lock race regression requires PostgreSQL.")

        barrier = threading.Barrier(3)
        results = []
        errors = []

        def reassign_worker():
            connections.close_all()
            try:
                client = self._client(self.org_a_token)
                barrier.wait(timeout=10)
                response = client.patch(
                    f"/api/organizations/tasks/{self.task.pk}/reassign/",
                    {},
                    format="json",
                    secure=True,
                )
                results.append(response.status_code)
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connections.close_all()

        workers = [
            threading.Thread(target=reassign_worker, daemon=True)
            for _ in range(2)
        ]
        for worker in workers:
            worker.start()

        barrier.wait(timeout=10)
        for worker in workers:
            worker.join(timeout=20)

        self.assertTrue(all(not worker.is_alive() for worker in workers))
        self.assertEqual(errors, [])
        self.assertEqual(sorted(results), [200, 400])
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, "pending")
        self.assertIsNone(self.task.rejection_reason)

    def test_reassignment_waits_for_volunteer_transfer_then_rechecks_tenant(self):
        if connection.vendor != "postgresql":
            self.skipTest("This row-lock race regression requires PostgreSQL.")

        profile_save_paused = threading.Event()
        release_profile_save = threading.Event()
        reassign_started = threading.Event()
        reassign_finished = threading.Event()
        worker_backend_pid = {}
        results = {}
        errors = []

        original_profile_save = VolunteerProfile.save

        def pause_transfer_save(profile, *args, **kwargs):
            if (
                profile.pk == self.volunteer.pk
                and profile.organization_id == self.org_b.pk
                and not profile.profile_completed
            ):
                # The approval signal has already acquired select_for_update()
                # on the volunteer profile before this save is reached.
                profile_save_paused.set()
                if not release_profile_save.wait(timeout=10):
                    raise TimeoutError(
                        "Timed out waiting to release volunteer profile row lock"
                    )
            return original_profile_save(profile, *args, **kwargs)

        def approve_transfer():
            connections.close_all()
            try:
                response = self._client(self.org_b_token).patch(
                    f"/api/organizations/applications/{self.transfer_application.pk}/update-status/",
                    {"status": "approved"},
                    format="json",
                    secure=True,
                )
                results["approval"] = response.status_code
            except Exception as exc:
                errors.append(f"approval worker: {exc!r}")
            finally:
                connections.close_all()

        def reassign_from_old_tenant():
            connections.close_all()
            try:
                db = connections["default"]
                db.ensure_connection()
                worker_backend_pid["pid"] = db.connection.get_backend_pid()
                reassign_started.set()
                response = self._client(self.org_a_token).patch(
                    f"/api/organizations/tasks/{self.task.pk}/reassign/",
                    {},
                    format="json",
                    secure=True,
                )
                results["reassignment"] = response.status_code
            except Exception as exc:
                errors.append(f"reassignment worker: {exc!r}")
            finally:
                reassign_finished.set()
                connections.close_all()

        approval_thread = threading.Thread(
            target=approve_transfer,
            daemon=True,
        )
        reassign_thread = threading.Thread(
            target=reassign_from_old_tenant,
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
                    "The transfer approval did not reach its locked profile update.",
                )

                reassign_thread.start()
                self.assertTrue(
                    reassign_started.wait(timeout=10),
                    "The reassignment worker did not start.",
                )

                deadline = time.monotonic() + 8
                waited_on_profile_lock = False
                while time.monotonic() < deadline:
                    if reassign_finished.is_set():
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
                            waited_on_profile_lock = True
                            break
                    time.sleep(0.01)

                self.assertTrue(
                    waited_on_profile_lock,
                    "Reassignment did not wait for the in-flight volunteer transfer.",
                )
            finally:
                release_profile_save.set()
                approval_thread.join(timeout=20)
                if reassign_thread.ident is not None:
                    reassign_thread.join(timeout=20)

        self.assertFalse(approval_thread.is_alive())
        self.assertFalse(reassign_thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results["approval"], 200)
        self.assertEqual(results["reassignment"], 404)

        self.volunteer.refresh_from_db()
        self.task.refresh_from_db()
        self.assertEqual(self.volunteer.organization, self.org_b)
        self.assertFalse(self.volunteer.profile_completed)
        self.assertIsNone(self.volunteer.qr_code)
        self.assertEqual(self.task.status, "failed")
        self.assertEqual(
            self.task.rejection_reason,
            "Original volunteer could not complete the task",
        )
