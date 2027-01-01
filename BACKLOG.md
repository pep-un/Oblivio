# Development backlog

Items are ordered by release and dependency. Implement only the agreed release. Each item must satisfy the common [Definition of done](CONTRIBUTING.md#definition-of-done); the checks below are item-specific additions. Product requirements are identified by F-numbers in [SPECIFICATIONS.md](SPECIFICATIONS.md), and implementation constraints are in [ARCHITECTURE.md](ARCHITECTURE.md).

## 0.1 — Exposure inventory

### [x] OB-01 — Project foundation

- **Depends on:** None.
- **Scope:** Django project at the repository root, single business app, custom user model and local development foundation.
- **Deliverables:** Settings, first migration, dependencies, local assets, startup documentation and tests.
- **Acceptance:** Fresh database migrates; native runserver serves the foundation page and local assets on loopback; SQLite persists data across restarts; configuration rejects missing secrets; application source link is available; no future-release model is created.
- **Verification:** Fresh installation, restart persistence, Django system checks and tests, dependency review, migration consistency.
- **Status:** Implemented and verified; ready for review. Local runserver, static delivery, SQLite restart persistence, fresh migrations, dependency consistency and all 9 Django tests passed.

### [x] OB-02 — Authentication and account isolation

- **Depends on:** OB-01.
- **Scope:** F01 account login/logout, administration and owner-scoping primitives.
- **Deliverables:** Authentication views, protected navigation, administrator account provisioning, reusable scoped querysets/mixins.
- **Acceptance:** Valid credentials authenticate; invalid credentials do not; logout ends the session; anonymous access to business screens is redirected; ordinary users cannot access Admin; direct or forged references to another account are denied.
- **Verification:** Authentication success/failure, logout POST and CSRF, permission boundaries with two independent users, scope tests for each protected view.
- **Status:** Implemented and verified; ready for review. All 24 tests passed, including same-origin browser form policy, native admin provisioning, authentication, POST/CSRF logout and two-account owner-scope isolation. Local HTTP login/logout verified with runserver. No business models introduced.

### [x] OB-03 — Profile and personal data attributes

- **Depends on:** OB-02.
- **Scope:** F01 profile lifecycle and attribute management.
- **Deliverables:** Profile and ProfileAttribute models/migrations, forms, profile/attribute views, administrative constraints.
- **Acceptance:** An account can manage its single current profile; database relationship remains one-to-many; several distinct values of one type are supported; empty/duplicate values are rejected; login email is not copied automatically; inactive and foreign attributes cannot be selected for new matches; the profile uses a read-only overview and a separate name edit screen, labeled Edit profile and Delete profile actions below the table, a shared toolbar with Filters left and Add attribute right, and a compact table sorted by displayed type, active state and case-insensitive value, with optional descriptive label pills in the Type column and accessible icon actions, type/status filters in a dropdown panel with Apply, Clear and an active-filter-count pill, and an authenticated avatar menu.
- **Verification:** Create/edit/delete and normalization tests, owner isolation, zero-profile onboarding, single-profile UI invariant, inactive attributes and forged IDs.
- **Status:** Implemented; automated checks passed, visual review pending. All 72 tests passed; the OB-02 database upgrade preserves existing accounts, and local HTTP profile creation and normalized duplicate rejection were verified. Migration 0004 restores the optional attribute label with empty values on existing rows and preserves remaining data (labels previously dropped by migration 0003 cannot be recovered); table rendering, avatar menu markup, local Bootstrap Icons font and CSS classes, django-tables2 rendering, django-bootstrap5 form rendering, validated owner-scoped django-filter type/status filters and dropdown active-count/invalid-panel behavior, a shared main template with reusable form/filter/table/action widgets and trusted view-selected content, isolated profile name editing, grouped compact table actions, normal-sized profile edit/delete actions below the table and aligned filter/add-attribute toolbar, inherited icon color, aligned form markup, right-aligned equal-width actions, optional label validation/rendering and CSRF are covered by tests. The UI extensions require no database migration. Browser-level visual verification remains pending (browser executable unavailable). Active current-profile attribute selection is provided for OB-04; no Resource or Match model has been introduced.

### [x] OB-04 — Resource and checkbox-based match creation

- **Depends on:** OB-03.
- **Scope:** F02 core Resource/Match models, manual multi-attribute creation, a paginated inventory, match details and shared resource editing with individual/bulk validation.
- **Deliverables:** Models/migrations, URL normalization, server-rendered checkbox form, transactional creation service, a paginated django-tables2 list, detail and shared resource edit views, and individual match formsets.
- **Acceptance:** One URL plus three selected attributes creates one Resource and three discovered Matches; only active current-profile attributes appear; repeat submission creates no duplicates or changes existing validation/notes; invalid URL, empty/foreign/inactive selections and partial failure create nothing; no remote fetching. Login and the root route lead to the match list; a successful submission or Cancel returns there. The list displays URL, site, attribute type, validation and removal state without raw attribute values or notes, is scoped to the current profile, and has bounded, stable pagination. Each row has compact Details and Edit actions. The detail screen reveals only the authorized match and its attribute. Edit opens a shared resource form showing the URL and all associated attribute checkboxes above a formset with per-match validation and notes, bulk validation (selected or all retained), and a single atomic Save. Unchecked matches are permanently deleted only with confirmation; new associations are discovered. At least one attribute must remain. URL conflicts and stale edits are rejected; changing the URL resets unchanged validations and clears previous removal dates.
- **Verification:** Canonical URL variants, multiple same-type attributes, form rendering without scripting, POST tampering, duplicate submissions, rollback, uniqueness constraints, network-disabled execution, list isolation and escaping, pagination, status display, navigation, detail escaping, resource/attribute edits, individual and bulk validation, confirmed deletion, URL conflicts, stale revisions, transactional rollback, tampered forms and authorization checks.
- **Status:** Implemented; automated checks passed, visual review pending. All 112 Django tests passed. Migration 0005 adds only Resource and Match; a fresh SQLite database and an OB-03 database with an existing account, profile and labeled attribute were verified. The manual add screen reuses the main template and shared form widget, validates active current-profile checkbox choices on POST, creates matches atomically without network access, and reports created/existing counts. Duplicate submissions preserve existing notes and validation. Linked attributes cannot change identity, and deletion confirmations explain cascading match deletion. An inventory at /matches/ uses the existing main and table widget, with fixed 25-row pagination, newest first, an Add matches action, wider non-wrapping Type, Validation and Removal columns, and no raw attribute values. The shared main and navigation use a centered fluid ten-column layout at the large Bootstrap breakpoint, with full width on small screens. Login and root navigation lead to the inventory; creation and cancellation return to it. Details and Edit icon actions reuse the generic row-action widget. Scoped generic detail and resource update views use the reusable form-fields widget; the resource editor supports reassignment of attributes, explicit confirmed association deletion, URL editing, individual validation and notes, and selected/all bulk validation. New matches start discovered; unchanged validation resets on URL change, previously removed status is cleared, and stale edits and URL collisions fail without partial changes. Save returns to the editor and Cancel returns to the inventory. Filters, manual resolution/reopening and dedicated deletion actions remain OB-05; no later-release model is introduced.

### [x] OB-05 — Match management

- **Depends on:** OB-04.
- **Scope:** F02 review, validation, resolution and deletion.
- **Deliverables:** Extend the OB-04 list and detail screens with reusable dropdown filters for URL, site, type, validation and removal state, manual resolution/reopening forms/services and dedicated deletion confirmation; manual validation is already provided by the resource editor.
- **Acceptance:** All allowed validation transitions work; negative is distinct from removed; only positive matches may resolve; reopening clears resolution; notes required for manual resolution/reopening; referenced attributes cannot be overwritten; deleting a match does not affect unrelated data. URL and site are literal, case-insensitive substring filters (site matches only the hostname, not the port, path or query). Filters combine on the current profile's bounded, paginated list, retain criteria through pagination and count valid active filters; invalid filters fail closed. The inventory provides direct confirmation of discovered matches using thumbs-up/down buttons; Mark removed is always visible but enabled only for unresolved positive matches, and Reopen remains available for removed matches. Notes are appended with the action and UTC timestamp rather than replacing earlier notes. Dedicated deletion is POST-only after confirmation and preserves the resource, attribute and unrelated matches; reject stale confirmations.
- **Verification:** State transition matrix, invalid transitions, reference protection, list/detail filtering, cross-user access, escaping, deletion cascades.
- **Status:** Implemented; automated checks passed, visual review pending. All 127 Django tests passed. Reuses django-filter, django-tables2, the shared filter dropdown, form and row-actions widgets. Manual validation remains in the resource editor; dedicated resolution/reopening and deletion services recheck profile, match identity and revision transactionally. The authenticated header has Profile, Matches and disabled Cases navigation pills; the current section remains active on its related pages, and Cases stays disabled until OB-07. No new migration, dependency, JavaScript, network access, Case or Event model.

### [x] OB-06 — Exposure inventory release gate

- **Depends on:** OB-01–OB-05.
- **Scope:** End-to-end quality and local operation of 0.1.
- **Deliverables:** Regression coverage, operating instructions, database backup/restore procedure and release notes.
- **Acceptance:** User can log in, manage a profile, create multiple matches from one form and evaluate exposures offline; no Case or Event model or screens are exposed; data survives restart and verified backup/restore; local operation meets architecture security controls.
- **Verification:** Full suite, two-user access matrix, CSRF/escaping checks, offline workflow, clean local startup and SQLite restoration.
- **Status:** Implemented; automated and local HTTP checks passed, visual review and release approval pending. All 135 Django tests passed (including direct discovered validation from the list with preserved filter/page, CSRF, revision and profile checks and disabled inapplicable removal controls, the offline form-to-form workflow, two-account GET/POST/CSRF access matrix, fresh migrations, a persistent database across processes, checked backup/restore and WAL data, and refusal to overwrite existing files or accept invalid snapshots). Django system and migration consistency checks passed. Native loopback runserver was verified on a disposable migrated database through real HTTP login, profile and three-match creation, local CSS/icon/font delivery, restart and HTTP login/data access after restoration to a new file. The standard-library snapshot utility and [OPERATIONS.md](OPERATIONS.md) document non-destructive backup/restore; [RELEASE_NOTES.md](RELEASE_NOTES.md) describes the 0.1 release candidate. No migration, dependency or Case/Event screen/model is introduced; only synthetic data was used. Browser-level visual review is still pending (Chromium unavailable in the test environment); no release tag or distribution has been created.

## 0.2 — Erasure management

### [ ] OB-07 — Cases and match grouping

- **Depends on:** OB-06.
- **Scope:** F03 case management and externalizable erasure domain.
- **Deliverables:** Case model, nullable Match.case migration, scoped forms, case list/detail/edit and state services.
- **Acceptance:** One case groups multiple same-profile matches; empty cases are valid but not resolvable; eligibility requires positive resolved matches and no discovered matches; changes invalidating eligibility reopen the case; deletion detaches matches; existing 0.1 data is preserved.
- **Verification:** Upgrade from 0.1, cross-profile grouping, empty/negative/mixed cases, transitions, deletion/detachment, rollback.
- **Status:** Implemented for review. Full verification pending three pre-existing UI test failures.

### [ ] OB-08 — Case events and timeline

- **Depends on:** OB-07.
- **Scope:** F04 event persistence and case activity tracking.
- **Deliverables:** Event model/migration, event service, chronological vertical timeline and manual action form.
- **Acceptance:** Every Event has exactly one required Case relation; manual actions accept comments and occurrence dates; automatic case and relevant match transitions create case-scoped events; chronology is newest first with stable ties; unrelated match changes create no Event; case deletion removes its timeline.
- **Verification:** Event relationship constraints, ordering/backdating, rollback, manual/automatic classification, foreign-case attempts, correction and cascading deletion.
- **Status:** Implemented for review. Full verification pending three pre-existing UI test failures.

### [ ] OB-09 — Plain-text correspondence

- **Depends on:** OB-07, OB-08.
- **Scope:** F05 dynamic erasure and reminder drafts.
- **Deliverables:** Trusted text templates, rendering service, scoped selection form, selectable subject/body preview.
- **Acceptance:** Draft uses current profile, selected eligible matches and case context; reminder can use original request date or placeholder; foreign/negative matches cannot enter a draft; no raw sensitive values by default; generation does not send anything or record a sent event.
- **Verification:** Both template renders, empty/invalid selections, placeholders, HTML escaping, non-delivery and no unintended state changes.

### [ ] OB-10 — Erasure management release gate

- **Depends on:** OB-07–OB-09.
- **Scope:** Integrated case workflow and upgrade readiness.
- **Deliverables:** Regression tests, updated operating guide and release notes.
- **Acceptance:** Existing matches can be grouped, commented on and used to generate a draft; case eligibility is enforced across all supported mutation paths; timeline remains consistent; 0.1 inventory remains usable; no organization or outbound monitoring feature is required.
- **Verification:** Full suite, representative upgrade, end-to-end case exercise, case access and deletion matrix, no outbound requests or correspondence dispatch.

## 0.3 — Monitoring and enriched correspondence

### [ ] OB-11 — Organizations and DPO contacts

- **Depends on:** OB-10.
- **Scope:** F06 organization/contact records and case association.
- **Deliverables:** Organization model, nullable Case.organization migration, organization CRUD, scoped case selection.
- **Acceptance:** Contacts are entered manually; cases can remain without an organization; multiple cases can reference a permitted organization; foreign-owner selection fails; organization deletion detaches cases without losing their matches.
- **Verification:** Upgrade, CRUD, email/URL validation, isolation, null contacts and deletion.

### [ ] OB-12 — DOCX and ODT correspondence

- **Depends on:** OB-09, OB-11.
- **Scope:** F06 contact-aware templates and file exports.
- **Deliverables:** Enriched text rendering context, two export adapters, authenticated download views.
- **Acceptance:** Both document formats contain the same rendered content as the text preview; missing contacts use empty fields/placeholders; exported files open correctly; downloads are scoped and generated in memory; no sending or archiving.
- **Verification:** Parse generated files with compatible readers, compare expected content, missing contacts, non-ASCII text, foreign-case denial, no server file residue.

### [ ] OB-13 — Safe retrieval and full-text extraction

- **Depends on:** OB-10.
- **Scope:** F07/F08 transport, extraction and matching primitives.
- **Deliverables:** Bounded transport interface, HTML/PDF extractors, normalized literal matcher, typed errors, network safety controls.
- **Acceptance:** Complete static HTML and text PDFs return expected normalized matches; unsupported/truncated/scanned/blocked content yields an error; unsafe destinations and redirects are refused; remote content is neither executed nor retained; real network access remains disabled until the safety gate passes.
- **Verification:** Synthetic parser fixtures, normalization edge cases, size/time/memory limits, redirect/DNS/IP/TLS tests, controlled egress and parser-isolation checks.

### [ ] OB-14 — Bulk URL import

- **Depends on:** OB-13.
- **Scope:** F07 submission, deduplication and analysis scheduling.
- **Deliverables:** Multiline URL form, line-by-line result summary, resource scheduling fields and import service.
- **Acceptance:** Valid URLs are normalized and queued; invalid lines are reported independently; the configured limit is enforced; no HTTP fetch occurs in a web request; full-text analysis creates one discovered match per detected active attribute, preserves existing records and retains resources with no matches.
- **Verification:** Empty/oversized/mixed submissions, repeated URLs, two-user isolation, no-web-fetch assertion, deterministic analysis with injected transport.

### [ ] OB-15 — Verification, scheduling and case resolution

- **Depends on:** OB-13, OB-14, OB-08.
- **Scope:** F08 automatic checks, technical state and case updates.
- **Deliverables:** Check command, Cron setup, manual enqueue action, latest technical state and Match presence fields, case event integration.
- **Acceptance:** Due resources are processed once per run; successful absence resolves eligible positive matches and reappearance reopens them; HTTP/parse failures preserve prior business state; inactive attributes are skipped; case eligibility is reevaluated; events exist only for affected cases; stale results cannot overwrite newer manual decisions.
- **Verification:** Present/removed/reappeared/error matrix, 404/410, scheduling/retry/locking, concurrent invalidation, mixed case and unassigned matches, atomic rollback.

### [ ] OB-16 — Monitoring release gate

- **Depends on:** OB-11–OB-15.
- **Scope:** Safe operational activation and workflow regression.
- **Deliverables:** Scheduled command and Cron guide, updated recovery procedure, network safety verification report and release notes.
- **Acceptance:** Import-to-review-to-check lifecycle works; all outbound security gates have passed before real fetching is enabled; checks never treat technical errors as removals; contact-aware exports work; supported prior data survives upgrade.
- **Verification:** Full suite, migration from 0.2, controlled end-to-end retrieval, scheduler restart and recovery, backup restore, privacy/log review and download isolation.

## 0.4 — Discovery

### [ ] OB-17 — Profile and search preparation

- **Depends on:** OB-16.
- **Scope:** F09 profile enrichment and user-controlled search queries.
- **Deliverables:** Additional attribute types as needed, scoped search selection/preview form, external search links.
- **Acceptance:** Query is built from explicitly selected active attributes; user sees exactly what would be disclosed before confirming; sensitive values are not preselected; no other profile data is included; query text does not enter logs or persistent records.
- **Verification:** Form and query composition, inactive/foreign attribute rejection, confirmation gating, privacy and logging checks.

### [ ] OB-18 — First search-provider plugin

- **Depends on:** OB-17.
- **Scope:** F09 provider abstraction and one approved integration.
- **Deliverables:** Provider contract, explicit registry, provider implementation/configuration, bounded result/error handling.
- **Acceptance:** One permitted provider returns URL candidates; configuration secrets stay outside Git; terms, costs and disclosure rules are documented; missing configuration, quota, timeout and invalid responses produce safe errors; no unauthorized scraping or standalone Events.
- **Verification:** Provider contract using fake transport, malformed responses, quotas and timeout, disabled/unconfigured state, controlled integration smoke test only when approved.

### [ ] OB-19 — Discovery import and release gate

- **Depends on:** OB-18, OB-14.
- **Scope:** F09 candidate selection, deduplication and release integration.
- **Deliverables:** Results view, selection-to-import service, regression tests and release notes.
- **Acceptance:** Only user-selected validated candidate URLs enter the existing import pipeline; results do not auto-confirm matches or modify profile values; failure discloses no secret or private data; existing manual inventory/monitoring workflows remain available.
- **Verification:** Fake-provider end-to-end selection, duplicate/invalid URLs, cross-user request tampering, full suite and supported upgrade.

## 0.5 — External accounts and multiple profiles

### [ ] OB-20 — Multi-profile interface

- **Depends on:** OB-19.
- **Scope:** F10 current-profile selection and lifecycle.
- **Deliverables:** Profile list/create/edit/delete, explicit switch action and shared session-profile resolver.
- **Acceptance:** One user can create and switch between several profiles; each screen and form reflects the selected profile; switching cannot expose or mutate another user's data; deletion invalidates stale session selection; existing single-profile accounts require no destructive migration.
- **Verification:** Two users with multiple profiles, session switching, direct URLs, stale/forged IDs, profile deletion and existing-account upgrade.

### [ ] OB-21 — External account inventory

- **Depends on:** OB-20, OB-11.
- **Scope:** F11 declared external accounts and data categories.
- **Deliverables:** ExternalAccount model/migration, scoped forms, list/detail/edit/delete screens.
- **Acceptance:** Account belongs to a profile and same-owner organization; optional identifier, status and categories can be maintained; no passwords/tokens or remote login are supported; closure is distinct from data erasure; organization deletion cannot leave broken mandatory links.
- **Verification:** CRUD, category validation, profile/organization ownership, protected deletion, closed vs active status and no network calls.

### [ ] OB-22 — External-account erasure cases

- **Depends on:** OB-21, OB-08, OB-09.
- **Scope:** F11 extending cases without requiring public exposures.
- **Deliverables:** Optional case/account relationship and confirmation timestamp, case forms/transitions, adapted correspondence context.
- **Acceptance:** A case can track erasure of an external account without a Match; closure alone does not resolve it; explicit erasure confirmation plus applicable match eligibility controls resolution; deleting/detaching the external account reevaluates state; ordinary public-exposure cases behave as before.
- **Verification:** Account-only and mixed cases, confirmation/reopening, organization and profile mismatch, detachment/deletion, timeline and correspondence regression.

### [ ] OB-23 — External accounts release gate

- **Depends on:** OB-20–OB-22.
- **Scope:** Integrated multi-profile and external-account workflow.
- **Deliverables:** Regression suite, upgrade/operating documentation and release notes.
- **Acceptance:** Existing single-profile data remains intact; both public-match and declarative account-erasure cases work in the appropriate profile; exports and search actions respect profile boundaries; no breach monitoring or external account authentication is introduced.
- **Verification:** Full suite, migration and restoration, end-to-end multi-profile exercise, cross-profile access matrix, privacy and scope review.
