# Aidora — Technical Evidence for Mozilla Fellowship

**Project creator and owner:** Yousef Abbas  
**Role:** Principal developer, technical lead, and ongoing maintainer  
**Project context:** Individual-led academic software engineering project; working software prototype, not a live humanitarian service.

This document maps concrete repository evidence to the applicant's technical contribution. It distinguishes implemented engineering work from unverified deployment or impact claims.

## 1. Project authorship and scope

I created Aidora and own the project. I led its end-to-end technical design and principal implementation, covering the Flutter mobile application, Django REST Framework backend, PostgreSQL data layer, API integration, authentication and role-aware workflows, testing, and delivery automation.

Aidora addresses coordination of humanitarian assistance between people requesting support, organisations, and volunteers. It includes Arabic and English user interfaces and workflows for service discovery, assistance requests, organisation review, volunteer tasks, and QR-based completion.

Aidora was developed in an academic context. It has not been confirmed as a live service used by humanitarian organisations or beneficiaries; it should therefore be presented as a working engineering project and prototype, not as evidence of field deployment or measured humanitarian impact.

## 2. Technical architecture

| Layer | Implemented technology / responsibility |
|---|---|
| Mobile application | Flutter and Dart; GetX state management; screens, controllers, models, and service layers |
| Backend | Python, Django, Django REST Framework |
| API boundary | REST/JSON endpoints connecting the mobile client and backend |
| Data persistence | PostgreSQL through Django ORM |
| Authentication | JWT access/refresh-token workflows; account verification and password-recovery flows |
| Authorisation | Role-aware beneficiary, volunteer, and organisation workflows enforced by backend endpoints |
| Delivery | Docker/Docker Compose development setup; GitHub Actions workflows |
| Mobile release automation | Android release build, signing from GitHub Secrets, GitHub OIDC / Google Workload Identity Federation, Firebase App Distribution, and workflow artifact upload |
| Quality checks | Flutter static analysis and unit/widget/integration test commands; Django system checks and backend tests against PostgreSQL |

See [system architecture](../architecture.md), [backend documentation](../../backend/README.md), [API integration guide](../../API_INTEGRATION_GUIDE.md), and [CI/CD notes](../ci-cd.md).

## 3. Verifiable GitHub engineering history

Examples of commits authored under the applicant's GitHub account:

- [Document system architecture and end-to-end technical ownership](https://github.com/YousefAbaas/Aidora/commit/47be8158117fb0cc8a295b1f2d2bc3bcbfbbe6f7) — architecture boundaries, ownership description, and technical responsibilities.
- [Correct API integration guide to match current token storage and client layers](https://github.com/YousefAbaas/Aidora/commit/6c3f78a72edfca1def6734cdb9ddb30bd8313bc3) — client/backend API integration and authentication documentation.
- [Configure Flutter API base URLs](https://github.com/YousefAbaas/Aidora/commit/5698ed26f08860ce127050607db413249d08ec7b) — environment endpoint configuration.
- [Automate signed Android APK distribution](https://github.com/YousefAbaas/Aidora/commit/923f9468b8399da9d9865226102580e964322ae2) — Android release/distribution pipeline work.
- [Provide PostgreSQL DATABASE_URL for Django tests](https://github.com/YousefAbaas/Aidora/commit/36ddaf74693fb91e21a87ea2cec2366e4b0feb4a) — backend CI database configuration.
- [Remove a production database dump from the public repository](https://github.com/YousefAbaas/Aidora/commit/4a87c33c8fd9a12f6790c73183b24b9928760962) — repository hygiene and protection of database exports.
- [Ignore production database exports and backup files](https://github.com/YousefAbaas/Aidora/commit/3db0f709d8d6b923343be961fa0810dbffaa9ea5) — prevent accidental reintroduction of database backup files.

These are illustrative links to specific engineering changes, not a claim that commit count alone measures project quality.

## 4. CI/CD evidence in the repository

Two separate GitHub Actions workflows are present in the repository.

### Flutter / Android workflow

File: [`.github/workflows/flutter-ci.yml`](../../.github/workflows/flutter-ci.yml)

The workflow configuration:

1. Runs on pushes and pull requests targeting `main`.
2. Sets up Java 17 and Flutter 3.47.0.
3. Installs Flutter dependencies.
4. Runs `flutter analyze`.
5. Runs unit, widget, and integration test commands separately.
6. Restores Android signing material at runtime from GitHub Secrets.
7. Authenticates to Google Cloud using GitHub OIDC / Workload Identity Federation.
8. Builds a signed Android release and invokes Firebase App Distribution.
9. Verifies and uploads the APK as a workflow artifact.
10. Removes restored signing files at the end of the job.

### Django backend workflow

File: [`.github/workflows/django-ci.yml`](../../.github/workflows/django-ci.yml)

The workflow configuration:

1. Runs on pushes and pull requests targeting `main`.
2. Starts a PostgreSQL 16 service container with a health check.
3. Sets up Python 3.13 and installs backend dependencies.
4. Runs `python manage.py check`.
5. Runs `python manage.py test` against the PostgreSQL service.

**Evidence boundary:** The workflow YAML files and related commits establish that the automation has been implemented in the repository. They do not, by themselves, prove the result of the latest GitHub Actions run. Before submission, add links or screenshots of recent successful runs if available.

**Release-permission hardening proposed in [PR #12](https://github.com/YousefAbaas/Aidora/pull/12):** the updated workflow separates ordinary Flutter analysis/tests from the release job. The release job, Google Cloud OIDC permission, Android signing secrets, and Firebase App Distribution are gated to a successful push on `main`; pull-request validation runs tests only. This workflow change is still on the open PR branch and is **not yet in `main`**. An older PR run, [46702058483](https://github.com/YousefAbaas/Aidora/actions/runs/46702058483), started before the gate was added and completed under the previous workflow: its logs show Google Cloud authentication, release APK construction, Firebase App Distribution upload, and artifact upload. This was an actual distribution from the old PR workflow, not merely a running job. The reviewed logs showed no evidence of credential exfiltration, but the event confirms that release credentials and distribution were available to PR validation before the proposed separation.

## 5. Verified GitHub Actions results

The latest runs found on the repository's `main` branch during this review were completed successfully on **15 November 2026**:

- [Django CI — successful run](https://github.com/YousefAbaas/Aidora/actions/runs/43721781747): PostgreSQL service container initialised; Python dependencies installed; Django system checks passed; Django tests passed.
- [Flutter CI — successful run](https://github.com/YousefAbaas/Aidora/actions/runs/43721781742): Flutter dependencies installed; static analysis and unit/widget/integration test steps passed; signed Android release build and Firebase App Distribution completed; APK verified and uploaded as an artifact; signing files cleaned up.

These links provide direct evidence that the configured pipelines have run successfully on `main`. They do not mean that the Mozilla preparation branch has been run through CI, and they do not establish real-world beneficiary use of Aidora.

### Additional verified pull-request CI — 24 November to 1 December 2026

The following workflow runs completed successfully on the pull-request head commits. Each corresponding PR has since been merged into `main`:

- **Backend hardening, PR #1:** [Django CI — run 56](https://github.com/YousefAbaas/Aidora/actions/runs/45071807629) and [Flutter CI — run 73](https://github.com/YousefAbaas/Aidora/actions/runs/45071807554), both successful on commit [dea9096](https://github.com/YousefAbaas/Aidora/commit/dea909640255a68132df9f3025503bd9e6bc5e6e). Merge commit: [05441b9](https://github.com/YousefAbaas/Aidora/commit/05441b9383a2f35e3703fa2c7492dcc2a81b3b77).
- **Android/mobile hardening, PR #3:** [Django CI — run 58](https://github.com/YousefAbaas/Aidora/actions/runs/45073134286) and [Flutter CI — run 75](https://github.com/YousefAbaas/Aidora/actions/runs/45073134396), both successful on commit [6e61193](https://github.com/YousefAbaas/Aidora/commit/6e611930bbe46f88a730e432bbb1c0866ce9e3a2). Merge commit: [490b53b](https://github.com/YousefAbaas/Aidora/commit/490b53ba2ca3737d2f077356dc7ba5601ccd15fb).
- **Ed25519 synthetic approval evidence, PR #9:** [Synthetic Community Policy API CI — run 68](https://github.com/YousefAbaas/Aidora/actions/runs/45272014135), [Django CI — run 83](https://github.com/YousefAbaas/Aidora/actions/runs/45272014009), and [Flutter CI — run 100](https://github.com/YousefAbaas/Aidora/actions/runs/45272013841), all successful on commit [ad29deb](https://github.com/YousefAbaas/Aidora/commit/ad29deb9c6f9459bd8050c858e58b84527bdd210). Merge commit: [af98656](https://github.com/YousefAbaas/Aidora/commit/af986565c59c3791af0740f42e2635bda0109615).

These results verify the tested PR-head changes. They are not a claim that an independent security audit was completed or that a production deployment is secure.



### Flutter release-gate validation — 1 December 2026

The updated workflow in PR #12 was exercised on PR head `59761e4b956ab85131d2fa2c32e15873ce10f38d` by [Flutter CI run 46702380982](https://github.com/YousefAbaas/Aidora/actions/runs/46702380982). The `analyze-and-test` job completed successfully and the `release` job was **skipped**, as expected for a pull-request event. The workflow file places `id-token: write` only on the release job and gates that job to a push on `refs/heads/main`. This verifies the proposed PR-path behavior on that tested commit; it does not prove that the change is active on `main`, nor does it test the trusted-main release path.

## 6. Security and engineering judgement

The 23 November 2026 internal review identified concrete backend and mobile security gaps. PR #1 and PR #3 subsequently merged remediations for QR authentication/ownership, secure-by-default API permissions, stronger OTP/QR randomness, account-enumeration behavior, production network configuration, and token logging. Further mobile credential-storage, 401-only session-refresh, and backend authorization work is under review in open PRs #13–#18; see section 6.2. These changes are not part of `main` unless and until merged. The commit history also records removal of a production database dump and rules to ignore database backups, but removal from the working tree did not erase the file from Git history.

These are evidence of security-conscious engineering practices. They should not be described as an independent penetration test, formal security certification, or comprehensive privacy audit.

### 6.1 Internal security review and remediation status — reviewed 23 November; repository status verified 24 November 2026 (AI-assisted, not an independent audit)

**Findings recorded in the 23 November internal review:**

- The QR completion endpoint needed explicit authentication and ownership enforcement.
- OTP generation and volunteer QR identifiers needed stronger randomness.
- The forgot-password endpoint exposed whether an email address was registered.
- The Android release configuration allowed cleartext HTTP too broadly, and mobile logs could expose token-bearing response bodies.
- A production database export (`backend/organizations_prod.sql`) had been removed from the working tree, but remains present in Git history. The file's historical contents were not exhaustively audited.
- Signing-related password strings in older commits (including historical commits `24a4938` and `2d7333d`) have not been verified as placeholders or real credentials.

**Merged remediation and validation:**

| Area | Verified status |
|---|---|
| Backend authentication and authorisation | PR #1 merged in [05441b9](https://github.com/YousefAbaas/Aidora/commit/05441b9383a2f35e3703fa2c7492dcc2a81b3b77). The default DRF permission is `IsAuthenticated`; `ScanQRAPIView` applies `IsRole`, which checks authentication and the allowed role. The PR also adds request ownership checks, cryptographically stronger OTP/QR generation, and a uniform forgot-password response. [Django CI](https://github.com/YousefAbaas/Aidora/actions/runs/45071807629) and [Flutter CI](https://github.com/YousefAbaas/Aidora/actions/runs/45071807554) passed on the PR head. |
| Android/mobile network and logging | PR #3 merged in [490b53b](https://github.com/YousefAbaas/Aidora/commit/490b53ba2ca3737d2f077356dc7ba5601ccd15fb). Release cleartext traffic is disabled; development allowances are isolated to debug configuration; token-bearing refresh response bodies are no longer printed, and response previews are debug-only. [Django CI](https://github.com/YousefAbaas/Aidora/actions/runs/45073134286) and [Flutter CI](https://github.com/YousefAbaas/Aidora/actions/runs/45073134396) passed on the PR head. |
| Synthetic policy API approval verification | PR #9 merged in [af98656](https://github.com/YousefAbaas/Aidora/commit/af986565c59c3791af0740f42e2635bda0109615). The API verifies Ed25519-signed synthetic evidence with configured public keys; the private signing helper is kept separate from API verification. [API CI](https://github.com/YousefAbaas/Aidora/actions/runs/45272014135), [Django CI](https://github.com/YousefAbaas/Aidora/actions/runs/45272014009), and [Flutter CI](https://github.com/YousefAbaas/Aidora/actions/runs/45272013841) passed on the PR head. |

### 6.2 Open security and regression-test pull requests — status verified 1 December 2026

The following work remains on open pull-request branches and is **not merged into `main`**. CI success is evidence about the tested commit only; it is not a security audit or proof of deployment.

- **Platform-backed mobile token storage — [PR #13](https://github.com/YousefAbaas/Aidora/pull/13):** moves access/refresh tokens to Android Keystore-backed secure storage and iOS Keychain, adds guarded migration from legacy plaintext storage, and handles refresh-token rotation as a pair. Current head: `43c62587ed336db0ed8dd13a9fceeb72950e4cb5`. [Django CI run 233](https://github.com/YousefAbaas/Aidora/actions/runs/46196453588) and [Flutter CI run 211](https://github.com/YousefAbaas/Aidora/actions/runs/46196453614) both completed successfully on that exact head. PR #13 remains open and unmerged.

- **Backend tenant isolation and verified-account enforcement — [PR #14](https://github.com/YousefAbaas/Aidora/pull/14):** adds organization/refugee ownership checks, verified-account requirements for JWT issuance and protected requests, stronger OTP/PIN controls, and safer task/QR authorization transitions. Current head: `7d262fa80b084bcece1fc982a759cdb16220ab17`. [Django CI run 227](https://github.com/YousefAbaas/Aidora/actions/runs/45596575688) and [Flutter CI run 205](https://github.com/YousefAbaas/Aidora/actions/runs/45596575672) both completed successfully on that exact head. PR #14 remains a Draft and is not merged.

- **Do not refresh a valid session after HTTP 403 — [PR #15](https://github.com/YousefAbaas/Aidora/pull/15):** limits forced token refresh to HTTP 401; HTTP 403 is treated as an authorization denial and must not trigger refresh or clear a valid local session. The branch was synchronized with the current PR #13 workflow commit using a two-parent merge commit, `04925336ae2ab4408f57c9689522b53773ca321b`. It now includes an authenticated-request regression test using a mock HTTP response, a future-expiry JWT, and a test token store; the test asserts that a 403 does not call the refresh path and does not clear the session. [Stacked Flutter Unit Tests — run 3](https://github.com/YousefAbaas/Aidora/actions/runs/46702497544) completed successfully, including `flutter analyze` and all 68 unit tests, on head `a8527dde6a5d76268bfddace3605028105f50af4`. A subsequent exact-head run, [Stacked Flutter Unit Tests — run 4](https://github.com/YousefAbaas/Aidora/actions/runs/46702556445), completed successfully on the current PR #15 head `e116307c4e2a75edbd036c9b3d91f63d8fd12d0f`. The job ran `flutter analyze` and all 68 unit tests; the logs explicitly show that an authenticated 403 response preserves a valid session without triggering refresh. PR #15 remains a Draft and is not merged. PR #15 remains a Draft and is not merged.

- **Tenant-isolation regression coverage — [PR #16](https://github.com/YousefAbaas/Aidora/pull/16):** adds tests for organization-level isolation. CI run [46248324350](https://github.com/YousefAbaas/Aidora/actions/runs/46248324350) completed successfully on head `58ccc246e31bb80cf532d28812b82e0051021021`. The PR remains open and Draft.

- **Task-assignment/volunteer-transfer race protection — [PR #17](https://github.com/YousefAbaas/Aidora/pull/17):** serializes assignment with volunteer transfers. CI run [46249795192](https://github.com/YousefAbaas/Aidora/actions/runs/46249795192) completed successfully on head `32849fff6402bf348f50c9729ddef753af6c7fea`. The PR remains open and Draft.

- **Volunteer-application tenant-isolation regression coverage — [PR #18](https://github.com/YousefAbaas/Aidora/pull/18):** adds tests for cross-organization application isolation. CI run [46250018461](https://github.com/YousefAbaas/Aidora/actions/runs/46250018461) completed successfully on head `a93c023e36e67301a47220172312e995d5601f99`. The PR remains open and Draft.

The PRs #16–#18 are stacked on PR #14 and one another. Their passing checks do not mean that their proposed changes are already available in `main`; review and merge order must respect those branch dependencies.

**Residual issues — do not describe these as resolved:**

1. The production database export remains in Git history. No history rewrite, credential rotation, or repository-wide historical secret audit is recorded here.
2. The old signing-related strings have not been classified as genuine or placeholder values. If any were genuine, revoke/rotate them and assess any associated exposure.
3. PRs #13–#18 remain open and unmerged. Do not describe their secure-storage, refresh-policy, tenant-isolation, or transfer-race changes as part of `main`.
4. PR #15 now includes an authenticated-request regression test proving that a 403 neither invokes refresh nor clears the secure session; the passing run is linked above. This remains project-level test evidence, not an independent security audit.
5. The work and CI results documented here are engineering evidence, not an independent penetration test, privacy assessment, or security certification.

The issuer-governance and SQLite registry proposals are separate documentation-only drafts in [PR #10](https://github.com/YousefAbaas/Aidora/pull/10) and [PR #11](https://github.com/YousefAbaas/Aidora/pull/11). They are not merged or implemented. Their unresolved authority, recovery, lifecycle, and transaction questions must be reviewed with the accountable host and affected communities before any runtime implementation.

This review was assisted by an AI tool. It is an internal engineering review, not an independent audit.

## 7. What this evidence does — and does not — establish

It supports that the applicant:

- created and owns Aidora;
- led its end-to-end design and principal implementation;
- can work across a mobile client, API backend, database, and delivery pipeline;
- has experience with automated checks, tests, signed builds, and release distribution;
- maintains technical documentation and repository hygiene.

It does **not** establish that Aidora has been deployed by an NGO, has an active verified user base, or generated measured field outcomes. The applicant confirms that, during the initial launch, he spoke directly with refugees and people seeking assistance and received positive initial feedback. No participant count, structured study protocol, written quotations, or measured outcome has been supplied. This should be described as early qualitative feedback, not a formal user study or formal co-design unless additional evidence supports that description.

## 8. Relevance to the Mozilla proposal

Aidora is evidence of transferable software engineering capability, not the proposed mental-health data-governance product itself. The proposed Mozilla project remains a concept that must be validated with SRHIN and affected communities. No integration with GENCurate or GENSCORE, access to sensitive records, or host endorsement should be claimed before explicit approval.
