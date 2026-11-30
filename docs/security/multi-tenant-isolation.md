# Multi-Tenant Isolation: Security Regression Tests

## Security objective

Aidora stores assistance requests for multiple organizations in the same database. An authenticated organization account must only be able to discover, read, approve, or reject requests assigned to the organization linked to that account. Guessing or changing a request ID must not cross that boundary.

This is application-level tenant isolation: each request is scoped by the authenticated user's organization, rather than trusting an organization ID supplied by the client.

## Data-access boundary

The organization endpoints under `/api/requests/org/` are expected to enforce the following rules:

| Operation | Required scope | Expected result for another organization's request |
| --- | --- | --- |
| List requests | `ServiceRequest.organization = request.user.organization` | Request is absent |
| Filter list by status | Apply status filter *after* tenant scope | Foreign request remains absent |
| Read request detail | Filter by both tenant and request ID | 404 |
| Approve request | Lock and select by tenant and request ID inside a transaction | 404; no state change or notification |
| Reject request | Lock and select by tenant and request ID inside a transaction | 404; no state change or notification |

Returning 404 for an out-of-tenant identifier avoids confirming whether another tenant's record exists.

## Regression coverage

The tests in `backend/service_requests/tests.py`, class `OrganizationRequestActionIsolationTests`, exercise two separate organization accounts and requests belonging to both organizations.

The suite verifies:

- The authenticated organization's list contains its own request and excludes the other organization's request.
- Adding a status query parameter does not widen the tenant scope.
- A foreign organization cannot read another organization's request by guessing its numeric ID.
- A foreign organization cannot approve or reject that request.
- Denied actions leave the request pending and create no refugee notification.
- The owning organization can approve its own pending request.
- A volunteer's previously valid QR code is rejected after the volunteer is transferred to a different organization, even when an old task is marked completed.
- A volunteer's completed task for a different request cannot be reused as proof to complete the current request.
- Two simultaneous QR scans against the same approved request produce exactly one successful completion; the second request observes the completed state and is rejected.
- Two simultaneous volunteer updates that request conflicting `completed` and `failed` states produce one accepted transition and one rejection; the persisted task state and rejection reason remain consistent.
- Concurrent `approve` and `reject` actions on one pending request produce one winning decision, one rejected transition, and exactly one matching notification.
- Duplicate concurrent approvals produce one state transition and one approval notification.
- Duplicate concurrent rejections produce one state transition and one rejection notification.
- An approval racing with the refugee's QR handover produces a consistent serial outcome: either the scan observes the still-pending request and is rejected, or it observes the committed approval and completes the handover. The approval notification is created exactly once.

These are API-level tests: they send requests through Django REST Framework's test client and then inspect persisted model state. This checks both the HTTP authorization result and the absence of unauthorized database side effects.

## Related controls

- `OrganizationRequestsAPIView` scopes the list queryset to `request.user.organization`.
- `RequestDetailsAPIView` scopes the detail queryset by organization and primary key.
- `ApproveButtonAPIView` and `RejectButtonAPIView` scope their locked queryset by organization and primary key inside `transaction.atomic()`.
- The database transaction and row lock protect the status transition from concurrent organization actions; tenant filtering determines which organization is allowed to reach that transition. `ScanQRAPIView` similarly locks the owning `ServiceRequest` row before checking its state and completing handover. `ConcurrentQRScanTests` uses `TransactionTestCase`, separate request threads, and PostgreSQL row locks to exercise two scans racing for the same request. The six PostgreSQL concurrency regressions cover QR replay, conflicting volunteer task transitions, competing approve/reject decisions, duplicate approvals, duplicate rejections, and approval-versus-handover ordering. They use `TransactionTestCase`, separate request threads, and database row locks. All six are skipped on non-PostgreSQL databases because SQLite does not provide equivalent `select_for_update()` semantics.

## Running the tests

From the `backend/` directory:

```bash
python manage.py test service_requests
```

The repository's Django CI workflow runs the full backend test suite against PostgreSQL. All six concurrency regressions specifically require that PostgreSQL test database. A successful local test run or a successful GitHub Actions run must be recorded separately; the presence of these test cases alone is not evidence that the latest commit has passed CI.

## Volunteer application tenant isolation

The organization application list returns volunteer contact and profile fields, so its queryset and status filter must remain scoped to the authenticated organization's applications. Status changes must also select the application by both application ID and organization ID before mutating it. `OrganizationApplicationTenantIsolationTests` checks that another tenant's volunteer email/profile data is not returned, status filters cannot widen the list, and a cross-tenant approval attempt returns 404 without changing the foreign application or resetting its volunteer profile.

## Volunteer assignment and transfer concurrency

- `AssignTaskListAPIView` and `AssignTaskAPIView` lock the approved request and the current volunteer profile before creating a task. This serializes assignment against the volunteer-profile row lock used during organization re-approval and transfer. `AssignTaskListVolunteerTransferRaceTests` proves that the list-based route waits for a concurrent transfer, re-evaluates the volunteer's organization and verification state after the lock is released, and creates neither a task nor an assignment notification for the old organization.

## Failed-task reassignment and volunteer transfer concurrency

`ReassignTaskAPIView` must lock the task row while checking and reopening a failed task, so concurrent volunteer updates or duplicate reassign requests cannot both act on a stale `failed` state. It then locks the assigned volunteer profile and rechecks that the profile is still verified and belongs to the task's organization. This second lock serializes reassignment with the approval signal that transfers a volunteer and clears their prior verification. `ReassignTaskSerializationTests` covers successful reopening, cross-tenant ID guessing, duplicate concurrent reassign requests, and a PostgreSQL-observed wait on the volunteer row lock during transfer. After transfer commits, the old organization receives 404 and the failed task remains unchanged.

## Scope and limitations

These tests cover organization-facing service-request endpoints and selected volunteer-to-refugee QR handover flows. They do not prove isolation for every model or endpoint in the application. Other tenant-sensitive areas—volunteer applications, organization services, uploaded files, notifications, and any future reporting/export endpoints—need their own access-control tests. They also do not replace a production security review or database-level tenant enforcement.


## Volunteer task updates and organization transfer concurrency

`TaskUpdateAPIView` must not authorize a status transition using a volunteer profile instance loaded before its transaction. It first locks the task row, then separately locks the volunteer profile and rechecks that the profile is still verified and belongs to the task's organization. The lock order is `Task -> VolunteerProfile`, matching the failed-task reassignment path. A transfer that commits while the update waits therefore causes the old-tenant update to return 404 without changing the task. `TaskUpdateVolunteerTransferRaceTests` exercises this ordering through the real organization-application approval endpoint and confirms the task remains pending after the volunteer is transferred. The PostgreSQL-only test observes the database lock wait through `pg_stat_activity`; it is skipped on databases without equivalent row-lock semantics.


## Volunteer task reads and organization transfer concurrency

Volunteer-facing task reads must use the current verified `VolunteerProfile`, not a reverse-relation instance that may have been cached before an organization transfer. `VolunteerHomeAPIView`, `VolunteerTasksAPIView`, and `TaskUpdateAPIView.get()` therefore acquire a row lock on the volunteer profile inside `transaction.atomic()` before reading tasks. The transaction remains open until aggregate/list queries, pagination, and serializer data have been evaluated. The approval signal uses the same profile row lock while changing the organization and clearing verification, so each read is serialized either before or after the transfer.

`TaskUpdateVolunteerTransferRaceTests.test_task_read_endpoints_wait_for_transfer_before_authorizing` starts the real organization-application approval flow, pauses it while it owns the profile row lock, and starts the detail, list, and home reads concurrently. It verifies that all three database sessions wait on `accounts_volunteerprofile` and that all three requests are denied after the transfer commits. The regression requires PostgreSQL row-lock semantics.


## Organization task reports and volunteer transfers

Organization task report reads and scoring must verify that the assigned volunteer is still verified by, and belongs to, the organization that owns the task. `TaskReportAPIView` locks the task row first and then locks the assigned `VolunteerProfile`; after the profile lock is acquired it rechecks both `organization_id` and `profile_completed`. The serializer uses that locked profile instance rather than a potentially stale joined object. A transfer that commits before the profile lock is acquired therefore makes both report reads and score updates return 404 for the former organization.

The consistent lock order is `Task -> VolunteerProfile`, matching task update and failed-task reassignment. `TaskReportVolunteerTransferRaceTests` exercises the real application approval signal against a concurrent score update, confirms the scoring request waits on the PostgreSQL profile row lock, and verifies that no points or report-review state changes after the transfer. A separate authorization regression verifies that a former organization cannot read or score the report even after the volunteer has completed verification with the new organization.


## Historical organization task views and volunteer profile privacy

A task remains historically associated with the organization that owned its service request. That historical relationship does not grant the former organization ongoing access to the volunteer's current profile. The shared `_volunteer_is_current_for_task()` serializer guard exposes volunteer identifiers, names, and current city in organization task lists and dashboards only when the volunteer profile is still completed and its current `organization_id` matches the task's service-request organization. Historical tasks remain visible, but those current-profile fields are null after transfer or verification removal. Regression tests cover both the task list and dashboard, including a control volunteer who remains verified with the owning organization.


## Historical volunteer applications and current-profile privacy

A volunteer application remains associated with the organization to which it was submitted. That historical application record may continue to show submission-time information such as the application phone number and motivation, but it must not expose live account or profile details after the volunteer profile is reassigned to another organization. `VolunteerApplicationDetailSerializer` therefore redacts the current account email, full name, and current profile fields when the live profile has a non-null `organization_id` that differs from the application tenant. Applicants whose profile has not yet been assigned to an organization, and volunteers currently assigned to the application tenant, remain visible to that tenant. Regression tests verify that the former organization retains the historical application without receiving updated profile PII, while the receiving organization can view its current application.


## QR handover and volunteer organization transfer concurrency

The refugee QR handover endpoint must serialize its volunteer eligibility check with the organization-application approval flow. It locks the service-request row first, then locks the matching volunteer-profile row before checking the QR token, current organization, and verification state. The approval signal also locks the volunteer-profile row while transferring the profile and clearing its old QR token. A handover that races with a transfer therefore waits and then rejects the old QR after the transfer commits, rather than completing a request using stale tenant membership. The lock order is `ServiceRequest -> VolunteerProfile`; the PostgreSQL-only regression observes the actual row-lock wait through `pg_stat_activity` and verifies that the request remains approved with no handover timestamp.
