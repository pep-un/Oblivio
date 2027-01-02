# Functional specifications

## Scope

Oblivio inventories public personal data exposures, supports requests for erasure and progressively automates exposure verification and discovery. It also supports a declarative inventory of external accounts in a later release.

Erasure is the only purpose of a Case. Access requests, rectification, objection, legal case management, search engine delisting, breach monitoring, confidence scores and automatic outbound correspondence are outside the scope. Removal from search results is not proof of erasure at the source.

## Release roadmap

| Capability | 0.1 | 0.2 | 0.3 | 0.4 | 0.5 |
|---|:---:|:---:|:---:|:---:|:---:|
| Authentication and single-profile interface | ✓ | ✓ | ✓ | ✓ | ✓ |
| Profile attributes and manual exposure inventory | ✓ | ✓ | ✓ | ✓ | ✓ |
| Manual match validation and removal tracking | ✓ | ✓ | ✓ | ✓ | ✓ |
| Cases, case events and timeline | — | ✓ | ✓ | ✓ | ✓ |
| Plain-text erasure and reminder templates | — | ✓ | ✓ | ✓ | ✓ |
| Organizations and manually entered DPO contacts | — | — | ✓ | ✓ | ✓ |
| DOCX and ODT correspondence | — | — | ✓ | ✓ | ✓ |
| Bulk URL import and HTML/PDF matching | — | — | ✓ | ✓ | ✓ |
| Manual and periodic automated checks | — | — | ✓ | ✓ | ✓ |
| Automated resolution and reopening | — | — | ✓ | ✓ | ✓ |
| Extended profile and first search provider | — | — | — | ✓ | ✓ |
| Multiple profiles per account in the UI | — | — | — | — | ✓ |
| Declarative external account inventory | — | — | — | — | ✓ |

## 0.1 — Exposure inventory

### F01 — Accounts and profiles

- Django username/password authentication; accounts provisioned by a trusted administrator; no public registration or default credentials.
- Distinguish the authentication account (User) from the monitored person (Profile). Each account may own multiple profiles in the data model. Through release 0.4, ordinary users manage exactly one profile in the interface; create it if missing. The account's profile is determined on the server, not from a submitted owner or profile ID.
- A profile has a display name and individually managed personal data attributes: full name, first name, last name, email, telephone, postal address, city, alias or other. Multiple attributes of the same type are allowed; each has a non-empty value, an optional descriptive label and an active flag. The label is entered after the value with contextual help and does not participate in matching or duplicate detection. The login email is not implicitly a profile attribute.
- The authenticated header provides Profile, Matches and Cases navigation pills with small icons and the current section highlighted across its related pages; Cases is disabled until case management is implemented in OB-07. It also provides a user menu at the top right with an account avatar, username, Profile and Log out actions. The profile overview displays its name in the heading without an edit form; a labeled Edit profile action opens a separate screen to change the display name and sits next to Delete profile below the attributes table. Above the table, align Filters to the left and Add attribute to the right in a shared responsive toolbar. Personal attributes are displayed in a compact table with type followed by the optional label as a pill, value, active state and grouped, accessible icon-only row actions. Sort the table by displayed type, active before inactive within each type, then by value alphabetically, ignoring case. Filter by attribute type and active status using a single dropdown panel containing the filter fields, Apply and Clear. Show a pill on the closed control with the number of active filters, only when at least one filter is applied. Clear restores the complete table. Do not send attribute values or labels in filter URLs.
- Referenced attributes retain their original type and value: create a replacement and deactivate the original instead of overwriting it. Inactive attributes remain readable in existing matches. Explicit deletion requires confirmation and explains cascading loss of related records.

### F02 — Resources and matches

- A Resource represents a public web URL scoped to a Profile; its website is derived from the URL. A Match represents the association of one Resource and one ProfileAttribute. The value and type are read dynamically from the attribute; the URL and host are read from the resource.
- On the manual add-match screen, enter a single URL and optionally a note. Render one checkbox per active attribute of the current profile, showing its type, value and optional descriptive label so attributes of the same type can be distinguished. Require at least one selection. The server generates and validates all choices.
- A successful submission creates or reuses one Resource and creates exactly one Match for every selected attribute not already associated with that resource. The operation is atomic; existing matches keep their validation, resolution and notes. Report created and existing counts. No page is downloaded.
- A new Match is DISCOVERED. Human validation may mark it CONFIRMED_POSITIVE (the exposure belongs to this profile) or CONFIRMED_NEGATIVE (irrelevant or false positive). Rejection is not removal.
- A confirmed positive match can be manually marked removed or reopened. Its resolution date is independent of validation; removed matches remain confirmed positive. A validation change away from positive clears resolution. Manual resolution and reopening require a note; append it to the existing notes with the action and UTC timestamp. These actions must preserve the validation decision and its date. Reject stale actions.
- Show a paginated inventory grouped by Resource in compact cards, all expanded by default. Each Resource header displays its hostname without a leading `www.`, a Source button with an external-link icon instead of the raw URL, timestamps and Case buttons aligned with the Resource actions; each Match occupies one compact line starting with its identifier, followed by its attribute type, validation controls, removal state and small icon Details/Edit actions. Raw attribute values, labels and notes remain masked in lists and are revealed only in scoped details or selection forms.
- Provide quick filters for To review (discovered), To erase (confirmed positive and not removed), Removed, No case and Confirmed negative on the same toolbar line as the filter widget. No filter is applied by default: all matches, including confirmed negative matches, are visible initially. The validation filter offers All validations (default), To review and each concrete validation state. Filters combine case-insensitive, literal partial text for URL and site (hostname only, excluding port and path), type, validation, removal and case assignment inside the shared filter dropdown with Apply, Clear and an active count. Every active filter, including quick-filter choices, remains visible and editable in that widget; quick filters do not open the widget on reload, while invalid choices still open its errors.
- Discovered matches show outline thumbs-up/down actions next to the attribute type for one-click positive/negative confirmation. Confirmed positive and negative states keep both thumb buttons visible: the current state is solid green/red and the alternative action is outline, with both linking to Match editing. Unresolved positive matches display an Online pill, resolved positive matches a Removed pill, and other states no removal pill. Use POST/CSRF, reject stale or non-discovered actions, preserve notes, and return to the filtered inventory. Mark removed is available only for unresolved confirmed positive matches; Reopen is available for removed matches. Dedicated deletion requires confirmation and leaves the resource, profile attribute and other matches intact. Permit note editing and confirmed deletion; do not silently change a match's resource or attribute.
- Match details are dedicated to one Match, its personal data, tracking state, notes and Case actions. Match editing changes only validation and notes with stale-revision protection. Resource URL and attribute associations are edited separately in the shared resource editor.
- The shared resource editor displays the editable URL and personal data checkboxes in pages of 100 choices, with the corresponding match rows on each page (new choices must be active; existing inactive matches may remain selected). Below, show the existing matches with individual validation, removal state and editable notes. A bulk validation selector applies to selected retained rows or all retained rows; saving commits shared and per-match changes together. Confirm the permanent deletion of unchecked matches. Require at least one selected attribute; new matches start discovered with empty notes. Reject an existing canonical URL instead of merging records with different histories. A changed URL clears previous removal dates and resets unchanged validation decisions to discovered; an explicitly changed or bulk-assigned status is a new validation. Reject stale or inconsistent edits.
- Screens: login, profile and attribute management, match list, add, detail and edit. Native administration is for trusted operators. All ordinary screens, choices and operations are isolated by account and current profile. No JavaScript is required.

## 0.2 — Erasure management

### F03 — Cases

- A Case represents an erasure effort and groups selected matches from the same profile. A match belongs to at most one case. A case may initially be empty. It has a title, description and open/resolved state. A Case can be opened from a Match with that Match optionally preselected; foreign or already assigned matches cannot be injected through the selection parameter.
- Manually attach or detach matches; reject cross-profile assignments. Inventory Resource headers show assigned Cases and unassigned counts without duplicating Case information on each Match row. Case detail uses the same Resource cards and compact Match lines as the inventory. Resolve a case only when it has at least one confirmed positive match, all positive matches are resolved, and no discovered matches remain. Negative matches do not contribute. Reopen a resolved case immediately if this condition ceases to hold.
- Case deletion requires confirmation and preserves its matches by detaching them.

### F04 — Case events

- Each Event belongs to exactly one Case and records an action in that case. No independent profile, resource, match, organization or other object attachment.
- Display a vertical timeline on the case detail, latest occurrence first, using a stable tie breaker. The timeline header provides an Add an event to the timeline action. Support manually entered action types: comment, request sent, reminder sent, response received and other. Every action can include a comment; a comment is mandatory for comment-only entries. Permit a past action date.
- Record case creation, match association changes, relevant validation/removal changes and case state changes automatically. Add a corrective event instead of silently editing history; deletion of a case removes its timeline. Events about communication are user-entered assertions, not proof of delivery.
- Manual match actions outside a case keep their current state, note and dates without creating Events.

### F05 — Correspondence

- Provide built-in plain-text erasure request and reminder templates with a formal legal tone, populated dynamically with the current profile and selected confirmed positive matches, without including the internal Case title. Eligible matches are preselected by default. Templates are available in English, French, German, Spanish and Italian, with a language selector defaulting to English. Preview the subject and body for manual copying. The reminder can use the date of the original request or an editable placeholder.
- Limit choices to confirmed positive matches within the case. No eligible selection means no generated request. Include relevant URLs and data types; do not include sensitive attribute values by default. Allow the user to adapt the generated text and supply a recipient manually.
- No email sending, reminder scheduling or message storage. Draft generation creates no event; an explicit Mark as sent action records the corresponding request_sent or reminder_sent Event in the case timeline.

## 0.3 — Monitoring and enriched correspondence

### F06 — Organizations and documents

- Maintain manually entered organizations and DPO contact details, associated with a Case (not with individual matches). Existing cases need no organization. No automated contact lookup.
- Populate correspondence with available organization/contact details. Offer DOCX and ODT downloads of the same generated request or reminder; no server-side archive and no automatic dispatch.

### F07 — URL import and extraction

- Accept one URL per line, up to 50 entries per submission by default. Deduplicate within the profile, report invalid and existing URLs per line and queue valid resources for analysis outside the web request.
- Read static HTML and text-bearing PDF documents. Use literal full-text matching against all active attributes of that profile; no OCR, link traversal, browser automation, private-page authentication or fuzzy matching.
- Create DISCOVERED matches for detected attributes, without changing an existing match's human validation. Store valid resources even when no matches are found. Show import and analysis outcomes; do not retain downloaded documents.

### F08 — Verification and resolution

- Allow on-demand checks and periodic checks, every seven days by default. Recheck active, confirmed positive matches, including removed matches so reappearance can be detected. Inactive attributes suspend automatic checks. Discovered and negative matches retain their human-validation state.
- A complete, successful analysis finding a value reports PRESENT; absence reports REMOVED and resolves the positive match. Reappearance reopens it. Removal means no occurrence in the successfully analyzed text, not guaranteed internet-wide erasure.
- Network, HTTP (including 404/410), access restrictions, parsing errors, partial content, unsupported formats and recognizable interstitials are separate technical errors; none may imply removal or change the prior business state.
- Show latest check attempt, latest success, outcome and technical error on the resource/match view, as appropriate. Record relevant check outcomes in the timeline only for cases containing affected matches. Unassigned resources have latest-check information but no Event history.
- Automatically resolve eligible cases under F03; reopen cases when eligibility is lost. No reminder workflow.

## 0.4 — Discovery

### F09 — Search providers

- Extend profile attributes and expose search options using selected attributes. Offer links to supported search engines and one automatic search-provider integration through a documented, permitted interface; no scraping of search results.
- Preview the search query and require explicit confirmation before disclosing selected values to an external search provider. Never send sensitive values by default or retain raw queries.
- Return candidate URLs and submit them through the F07 import pipeline after user selection. Present progress and results without creating stand-alone Events. Do not enrich the profile from discovered pages or auto-confirm matches.

## 0.5 — External accounts and multiple profiles

### F10 — Multiple profiles

- Let an account create, select, edit and delete multiple profiles. Keep one current profile per session, including for all forms and search/monitoring actions; make switching explicit. Never expose another account's profiles.

### F11 — External accounts

- Maintain a declarative inventory of accounts at external organizations: optional identifier, status, declared categories of personal data held and notes.
- No credential storage, remote login, private data scraping or automated account discovery. Account closure and confirmed data erasure are separate outcomes.
- Allow a case to address erasure of data held in an external account without a public match. For a case linked to an external account, resolution requires explicit confirmation of account data erasure, no discovered matches and no unresolved confirmed positive matches. Such a case may resolve without public matches. Closing the account alone does not resolve a case. Cases that are not linked to an external account continue to follow F03.

## Reference

- [EU General Data Protection Regulation, Article 17](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng) — background for erasure requests; templates must not promise a legal outcome.
