# Technical architecture

This document defines technical boundaries and persistence. Functional behavior is specified in [SPECIFICATIONS.md](SPECIFICATIONS.md); delivery and verification are tracked in [BACKLOG.md](BACKLOG.md).

## 1. Application structure

A single Django project and a single business application, `oblivio`, with Django 5.2 LTS (latest security patch), Python 3.12+, SQLite, Django ORM, Auth, Admin, Forms and Templates, with django-bootstrap5 for form rendering, django-tables2 for HTML tables and django-filter for validated query filters. These extensions are server-side Python dependencies pinned in requirements.txt; Bootstrap 5 CSS and the complete Bootstrap Icons 1.13.1 icon-font stylesheet and WOFF/WOFF2 fonts are served locally. Use the standard `bi bi-*` classes; retain the upstream MIT license in the vendor directory. No CDN is needed. Render standard HTML on the server, with ordinary form submissions and redirects; no client-side framework or JavaScript dependency. Use English source names, documentation and initial UI strings, with Django translation facilities where appropriate.

For now, use Django's native development server (`runserver`) on loopback with local SQLite. Keep manage.py, configuration, the business application, templates, static assets and documentation at the repository root. Scheduled checks use Django management commands and Cron from 0.3. No queue/broker, separate business apps, API framework, headless browser or OCR engine.

Suggested code layout (create modules when their functionality is implemented):

```text
requirements.txt
manage.py
config/                     # project configuration, settings, URLs, WSGI
oblivio/                    # single business app
    models.py
    managers.py
    forms.py
    views.py
    urls.py
    admin.py
    migrations/
    services/               # multi-object use cases
    tests/
    extractors/             # 0.3: HTML/PDF extraction
    management/commands/    # 0.3: scheduled checking
    search/                 # 0.4: provider interfaces and implementations
templates/
    main.html               # shared document and navigation; includes the view's content
    pages/                  # content specific to a screen
    widgets/                # common forms/confirmations, filters, tables, row actions
    correspondence/         # 0.2: trusted plain-text templates
static/
```

Prefer normal Django models, custom QuerySets, ModelForms and class-based views. Put simple state predicates and invariants on domain objects; use focused services for operations spanning multiple objects. Avoid generic repositories over Django ORM and implicit signals for critical state changes. All mutation entry points, including administration and commands, must enforce domain invariants. Use short atomic transactions; model validation alone is not automatically executed by `save()`.

## 2. Data model

### Introduction and evolution

| Model | Introduced | 0.1 | 0.2 | 0.3 | 0.4 | 0.5 |
|---|---|:---:|:---:|:---:|:---:|:---:|
| User | 0.1 | ✓ | ✓ | ✓ | ✓ | ✓ |
| Profile | 0.1 | ✓ | ✓ | ✓ | ✓ | ✓ |
| ProfileAttribute | 0.1 | ✓ | ✓ | ✓ | ✓ | ✓ |
| Resource | 0.1 | ✓ | ✓ | ✓ | ✓ | ✓ |
| Match | 0.1 | ✓ | ✓ | ✓ | ✓ | ✓ |
| Case | 0.2 | — | ✓ | ✓ | ✓ | ✓ |
| Event | 0.2 | — | ✓ | ✓ | ✓ | ✓ |
| Organization | 0.3 | — | — | ✓ | ✓ | ✓ |
| ExternalAccount | 0.5 | — | — | — | — | ✓ |
| **Total** | | **5** | **7** | **8** | **8** | **9** |

Use BigAutoField primary keys and timezone-aware timestamps; UTC storage and UTC display timezone by default, with a configurable display timezone. Tables below specify target fields at introduction, with additive changes explicitly identified. Avoid unused foreign keys to entities not yet introduced. No separate Website, Check, MailTemplate or SearchEngine database model.

### 0.1 — Core entities

| Model | Fields and relationships |
|---|---|
| User | Django AbstractUser; configure AUTH_USER_MODEL before first migration. |
| Profile | owner FK User CASCADE; display_name CharField(120); created_at, updated_at. No unique owner constraint. |
| ProfileAttribute | profile FK CASCADE; kind TextChoices; value CharField(512); label CharField(120), optional; active Boolean default true; created_at, updated_at. |
| Resource | profile FK CASCADE; url URLField(2048); created_at, updated_at. Hostname is a derived property. |
| Match | resource FK CASCADE; attribute FK CASCADE; validation_status TextChoices; validation_at nullable; resolved_at nullable; notes TextField blank; created_at, updated_at. |

### 0.2 — Erasure entities

| Model | Fields and relationships |
|---|---|
| Case | profile FK CASCADE; title CharField(200); description TextField blank; resolved_at nullable; created_at, updated_at. |
| Event | case FK CASCADE, required; event_type TextChoices; source TextChoices MANUAL/AUTO; comment TextField blank; metadata JSONField(default=dict); occurred_at, created_at. |
| Match (extension) | case FK Case SET_NULL, nullable. |

Event has exactly one object relationship: its required Case foreign key. Its ownership is derived through Case.profile.owner. No generic foreign key, separate actor/profile/resource/match foreign key or standalone event. Metadata holds bounded structured facts such as transition types, counts and outcomes, not copies of profile values, full URLs, remote content or raw queries. Comments are editable only through corrective events in normal operation.

### 0.3 — Organizations and verification state

| Model | Fields and relationships |
|---|---|
| Organization | owner FK User CASCADE; name CharField(200); website URLField optional; dpo_name CharField(200) optional; dpo_email EmailField optional; postal_address TextField blank; privacy_policy_url URLField optional; notes TextField blank; created_at, updated_at. |
| Case (extension) | organization FK Organization SET_NULL, nullable. |
| Resource (extension) | active Boolean default true; next_check_at nullable; scan_mode ALL/TRACKED; request_version positive integer; last_attempt_at nullable; last_success_at nullable; last_check_outcome NEVER/SUCCESS/ERROR; last_error_code blank; last_http_status nullable. |
| Match (extension) | last_checked_at nullable; last_presence UNKNOWN/PRESENT/REMOVED; no error value in presence enum. |

Resource keeps the most recent attempt outcome; Match keeps the most recent conclusive presence result, if any. Technical failures do not overwrite conclusive Match fields or its validation/resolution. One automatic check Event per affected Case per resource check is sufficient; aggregate outcome/counts in metadata. No stand-alone check history table: checks without a Case retain current technical state on Resource and Match. Relevant case-state transitions have their own Events.

### 0.4 — Search

No new persistent model is required. Extend ProfileAttribute.kind additively when an approved provider needs further types. Store provider configuration and credentials outside the database/repository unless a later requirement demonstrates the need for persistence.

### 0.5 — External accounts

| Model | Fields and relationships |
|---|---|
| ExternalAccount | profile FK CASCADE; organization FK PROTECT; identifier CharField(255) optional; status ACTIVE/CLOSED/UNKNOWN; data_categories JSONField(default=list), validated list of strings; notes TextField blank; created_at, updated_at. |
| Case (extension) | external_account FK ExternalAccount SET_NULL, nullable; account_erasure_confirmed_at nullable. |

External accounts belong to the same user as their organization. Case remains the erasure effort and can link to at most one external account; multiple cases may refer to that account. The optional case organization, if set, must match the linked account's organization. A case that loses its external account must not remain resolved solely because of an old account-erasure confirmation; clear that confirmation and reevaluate the case.

### Target relationships

```mermaid
erDiagram
    USER ||--o{ PROFILE : owns
    PROFILE ||--o{ PROFILE_ATTRIBUTE : defines
    PROFILE ||--o{ RESOURCE : tracks
    RESOURCE ||--o{ MATCH : contains
    PROFILE_ATTRIBUTE ||--o{ MATCH : identifies
    PROFILE ||--o{ CASE : handles
    CASE o|--o{ MATCH : groups
    CASE ||--o{ EVENT : records
    USER ||--o{ ORGANIZATION : maintains
    ORGANIZATION o|--o{ CASE : concerns
    PROFILE ||--o{ EXTERNAL_ACCOUNT : inventories
    ORGANIZATION ||--o{ EXTERNAL_ACCOUNT : provides
    EXTERNAL_ACCOUNT o|--o{ CASE : concerns
```

### Integrity and lifecycle

- UniqueConstraint(Resource.profile, Resource.url) and UniqueConstraint(Match.resource, Match.attribute). Canonicalize conservatively: lowercase scheme and host, IDNA hostname, remove default port and fragment, normalize empty path to slash. Preserve path, query and HTTP/HTTPS distinction. Reject non-HTTP(S), userinfo, control characters and ambiguous URLs.
- Match, attribute, resource and any linked case must share a profile. Case/organization ownership must agree. Apply cross-table checks in services/forms/admin; simple database CheckConstraints cannot enforce joined ownership.
- Require non-empty attribute values and disallow duplicate normalized values of the same kind within a profile. Validate NFKC, casefold and collapsed whitespace equivalence in the model validation used by application and admin forms; use a database uniqueness constraint for exact duplicates. Do not store a duplicate normalized value or copy attributes onto matches. Protect referenced type/value against in-place edits.
- Match validation status is DISCOVERED, CONFIRMED_POSITIVE or CONFIRMED_NEGATIVE. A CheckConstraint permits non-null resolved_at only for CONFIRMED_POSITIVE. Derive Match.is_resolved and Case.status from resolved_at. In 0.2+, reevaluate case eligibility after any relevant match mutation, including deletion and detachment. Clear stale resolution and record an Event in the same transaction.
- Profile ownership cannot be changed through normal UI. Up to 0.4, resolve the sole profile server-side; provision exactly one through supported operations, and fail closed on ambiguous existing profiles. From 0.5, validate the session's current profile against the authenticated user on every request.
- Delete resources/attributes by cascading their matches; reevaluate affected cases. Deleting a case detaches matches and cascades its events. Deleting a profile cascades its business objects. Deleting an external account clears case linkage and reevaluates affected cases. Protect organization deletion while an external account refers to it; otherwise detach associated cases. Explain data loss before deletion; support explicit removal of case history containing private comments. Backups have an operator-controlled retention policy.
- Index common filters: Profile(owner), Match(resource, validation_status), Case(profile, resolved_at), Event(case, occurred_at), Resource(profile, next_check_at) when those fields exist. Timeline order: -occurred_at, -id.

## 3. Request handling

Use LoginRequiredMixin and owner/profile-scoped querysets for every business view. OwnerScopedQuerySetMixin in oblivio.mixins requires an explicit owner-ID lookup on each object view and filters against the authenticated user’s primary key. Filter foreign-key choices on both GET and POST; reject tampered data rather than filtering it silently. Return 404 for direct requests to another user's objects. Use POST/CSRF for mutations.

### Manual add-match contract

Use a regular Django Form with URLField, optional notes, and required ModelMultipleChoiceField(widget=CheckboxSelectMultiple). In the form constructor, populate the attribute queryset with active attributes for the server-resolved profile. Set it on every request, including bound POST forms. Checkbox labels show the attribute type, value and optional descriptive label. The descriptive label does not participate in matching or duplicate detection. No hidden profile selector or JavaScript is needed.

After successful validation, a service receives the profile, canonical URL and validated attributes. Recheck ownership/activity inside transaction.atomic; create/reuse Resource, then create/reuse each unique Match in DISCOVERED state. Handle uniqueness races without overwriting existing records. Apply notes only to newly created matches. Any invalid selection or failed write rolls back the complete operation; on success use POST-redirect-GET with created/existing counts. If there are no active attributes, prompt the user to create one.

### Shared resource editor

Use a scoped Resource update view at /resources/:id/edit/ (the former match edit route redirects to it). Reuse the URL/checkbox fields of the add form and the shared field widget. A Django formset presents the existing matches' validation, notes and bulk-selection controls; a bulk form can explicitly assign one validation status to selected or all retained rows. Recheck the exact match IDs, profile, active or already-linked attributes and an opaque revision covering the resource and matches in one atomic service. Require confirmed removal of unchecked associations and at least one selected attribute; create newly selected matches in DISCOVERED state with empty notes. Reject canonical URL conflicts instead of merging histories, reset unchanged validation and previous resolution on URL change, and preserve notes unless edited. Manual validation updates validation_at for confirmed states, clears it in DISCOVERED and clears resolution when leaving confirmed positive. Do not fetch any URL. Redirect back to the resource editor after saving.

### Match review and deletion

Use a scoped MatchFilter on the existing inventory queryset (URL and hostname substring text, attribute type, validation status and removal state). Use `icontains` for the URL; since Resource.hostname is derived, use an escaped, hostname-anchored `iregex` on the canonical URL for Site, keeping pagination in the database without a new field. Treat removed and not removed as positive validation only; not applicable covers discovered and confirmed negative. Invalid choices return no rows and open the shared filter dropdown. Preserve active filters across the bounded pagination. The resource editor provides full manual validation. For discovered rows only, the django-tables2 validation TemplateColumn renders a compact POST/CSRF form with two Bootstrap Icons submit buttons, status choice and opaque revision; the scoped match-validation endpoint transactionally rechecks the match and discovered state before calling the existing validation transition helper. Preserve notes and redirect only to the inventory with its known filter/page query parameters; reject stale and invalid actions. Mark removed remains visible as a native disabled button when unavailable, and Reopen appears for removed matches. Use a scoped resolution update form with explicit remove/reopen action, required note and opaque match revision; services recheck profile, revision and positive/current resolution state inside a transaction, append the UTC action note without replacing old notes, and update only resolved_at, notes and updated_at. The dedicated DeleteView requires a current revision and confirmed POST/CSRF; delete only the match, preserving the resource, attribute and other associations. No Case/Event model or external requests at this stage.

### Routes by release

| Release | Routes / operations |
|---|---|
| 0.1 | /accounts/login/ (GET/POST), /accounts/logout/ (POST), /profile/ and /profile/attributes/ (list/create/edit/delete), /matches/ (list), /matches/new/, /matches/:id/, /matches/:id/edit/ (redirect to /resources/:id/edit/), /resources/:id/edit/, /matches/:id/validation/ (POST), /matches/:id/resolution/, /matches/:id/delete/, /admin/. |
| 0.2 | /cases/ (list/create/detail/edit/delete), /cases/:id/events/, /cases/:id/resolution/, /cases/:id/correspondence/; attachment/detachment through case edit. |
| 0.3 | /organizations/ CRUD, /resources/import/ and /resources/:id/check/ (POST schedules a check), scoped document downloads from case correspondence. |
| 0.4 | /search/ (preview, confirm, results and import selection). |
| 0.5 | /profiles/ CRUD and explicit profile switching; /external-accounts/ CRUD. |

Render application pages through main.html with fluid Bootstrap containers, full width on small screens and centered at ten of twelve columns from the large breakpoint; align navigation to the same grid and let responsive tables use the available width. Use Bootstrap nav-pills for Profile, Matches and the disabled Cases control (until OB-07); determine the active section from the resolved route name, with the navigation wrapping below the brand and account menu on narrow screens. Select the included content in trusted view code, never from request parameters. Reuse the widgets for forms and confirmations, filters and table actions rather than creating a template per CRUD operation. Use standard Django forms and auto-escaped templates. Render fields with django-bootstrap5, keeping a compact help disclosure and aligned checkboxes where required. Use django-tables2 with its Bootstrap 5 responsive template, a reusable table widget for semantic row headers and reusable row actions for list views; enable sorting and pagination where the screen requires them. Apply explicit django-filter FilterSets only to already owner/profile-scoped querysets. Render filter forms inside a reusable native details/summary dropdown styled by Bootstrap, with Apply, Clear and a count of valid populated visible fields; keep invalid forms open so their errors are visible. Profile attribute filters are limited to type and active status; invalid choices show errors and no results, and values or labels must never be submitted as search parameters. Application forms use a consistent responsive Bootstrap grid with aligned labels and fields, stacking labels above inputs on narrow screens. Full-page form actions are right-aligned below the fields, with the secondary outlined Cancel link first and the primary action rightmost. Use normal-sized Bootstrap buttons except for compact table row actions. Place profile editing and deletion together below the table and filters/add-attribute on opposite sides of its toolbar; allow the groups to wrap on narrow screens. Labeled page actions use uniform widths; compact table actions use a separate uniform width. Group adjacent compact row actions with Bootstrap button groups; icons inherit the foreground color of their controls through the local Bootstrap Icons font. Root redirects to the match inventory. No network request is performed by the application before 0.3. No mutation via GET. Administration is restricted to trusted operators; do not expose unrestricted business models to ordinary users through Admin.

### Correspondence pipeline (0.2+)

Trusted, repository-versioned text templates receive an explicit minimal context; user input is data, never template source. Render subject/body in memory and provide selectable text for manual copy. From 0.3, use python-docx and a maintained ODT library (initial candidate: odfpy, subject to dependency review) to export the same content in memory. Authorize each download. Never render remote HTML or store generated documents.

## 4. Monitoring pipeline (0.3+)

HTTPX or an equivalent transport capable of enforcing the outbound controls below, BeautifulSoup for HTML and pypdf for PDF are initial candidates. Keep transport, extraction and matching separate:

- Transport returns bounded bytes and content metadata or a typed error.
- Extractor interface: supports(content_type, prefix) and extract(body) -> text or typed error. HTML excludes script, style and comments; PDF uses its complete text layer. Empty, partial, scanned, encrypted or unsupported documents are inconclusive when completeness cannot be established.
- Matcher uses Unicode NFKC, casefold and collapsed whitespace, with a non-empty literal substring for each active attribute. One fetch per Resource per run, with ALL (import/discovery) and TRACKED (existing positive matches) modes. ALL may create discovered matches; successful results also update any eligible positive matches. No score.
- `check_resources` selects due resources in bounded batches under a nonblocking interprocess lock on a local filesystem. Web requests enqueue by setting next_check_at and scan_mode; Cron invokes the command. Do not hold DB transactions while fetching/parsing. Respect host rate limits.
- Increment request_version for newer requests and changes invalidating queued work (manual match transitions, attribute/profile edits or deletion, membership changes and resource activation). Snapshot version and affected IDs before fetching; revalidate before a short atomic write. Discard stale results without losing newer requests. Coordinate any concurrent writes using transactions and conditional updates; an unsafe race must not overwrite manual decisions.
- On successful checks, update technical fields and affected matches separately; reevaluate cases and write case events atomically. On technical error, persist the error and attempt time without changing conclusive presence or business state. Default schedule seven days after success; transient failure retry no sooner than 24 hours, respecting Retry-After.

### Outbound safety gate

Do not enable real fetches until all controls are implemented and tested.

- Public HTTP(S) only, standard ports; reject IP literals, credentials, private/local/link-local and cloud metadata destinations, and mixed public/private DNS answers. Validate all resolved A/AAAA addresses, connect to a validated public IP while preserving Host/SNI and TLS verification; do not independently re-resolve after validation. If the transport cannot enforce this, disable real fetching. Add outbound network restrictions as defense in depth.
- Limit redirects to three; revalidate every hop, forbid HTTPS downgrade. Disable implicit proxies, remote cookies, authentication and referrers. Respect site restrictions and robots.txt.
- Bound streamed response size (initial HTML 5 MiB, PDF 20 MiB), PDF page count (100), extracted text (2 MiB), total network time (30 seconds) and parse time (15 seconds). Limit decompression and memory. Isolate parsers in a restricted process without network, secrets or the personal-data files. Reject incomplete or ambiguous responses.
- No raw response storage or rendering. Use synthetic fixtures, deterministic fake transports and isolated controlled infrastructure for verification. A failure to satisfy safety requirements blocks real network activation.

## 5. Search integration (0.4+)

Define a SearchProvider protocol or abstract class with search(query) returning a bounded list of SearchResult objects (candidate URL, optional title), plus typed failures. Register available providers explicitly. Select a documented permitted integration after reviewing privacy, cost, terms and quotas. Outbound calls use established safety controls and configured endpoints; only explicitly confirmed values may leave the application. Do not retain raw queries. DiscoveryService validates candidate URLs and submits selected resources to the existing import pipeline. No persistent search-engine table or unrelated Event.

## 6. Local development and data security

- Use Django Auth sessions/password hashing, CSRF, explicit loopback allowed hosts and a secret key supplied through the process environment. The local development server uses DEBUG=True: keep it on loopback and do not expose it to other hosts. Retain Django’s default same-origin referrer policy so same-origin HTML form submissions preserve their origin for CSRF checks. External links use noopener/noreferrer; no external asset CDN or telemetry.
- SQLite uses a persistent local file at db.sqlite3 by default. Keep transactions short. SQLite is not encrypted by default; restrict permissions and protect local storage and backups. Use SQLite's backup API for consistent copies and verify restoration with the application stopped. The local `scripts/sqlite_snapshot.py` tool uses the standard library, opens the source read-only, exclusively creates an owner-only destination on POSIX, checks SQLite integrity and foreign keys, and refuses to overwrite an existing database or sidecar. Restore to a new path and verify with the application before switching `DATABASE_PATH`; see [OPERATIONS.md](OPERATIONS.md).
- Validate DJANGO_SECRET_KEY, optional DATABASE_PATH and TIME_ZONE. Document local startup, upgrades, backup/restore and, from 0.3, the scheduled command.
- Use Django’s standard logging during local development. Do not include profile values, raw provider queries, correspondence or private comments in application-generated log messages. Error messages must not disclose other accounts or secrets.

## References

- [Django 5.2 — custom user model](https://docs.djangoproject.com/en/5.2/topics/auth/customizing/)
- [Django 5.2 — form fields](https://docs.djangoproject.com/en/5.2/ref/forms/fields/)
- [Django 5.2 — widgets](https://docs.djangoproject.com/en/5.2/ref/forms/widgets/)
- [Django 5.2 — transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/)
- [Django 5.2 — constraints](https://docs.djangoproject.com/en/5.2/ref/models/constraints/)
- [OWASP — SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- [pypdf — text extraction](https://pypdf.readthedocs.io/en/latest/user/extract-text.html)
- [GNOME Human Interface Guidelines — buttons](https://developer.gnome.org/hig/patterns/controls/buttons.html)
- [GNOME Human Interface Guidelines — dialogs](https://developer.gnome.org/hig/patterns/feedback/dialogs.html)
- [GitLab Pajamas — button alignment and order](https://design.gitlab.com/components/button/)
