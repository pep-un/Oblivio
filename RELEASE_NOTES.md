# Release notes

## Unreleased — OB-07 and OB-08

Cases group matches within a profile and record automatic changes and manual
actions in an append-only timeline. Back up SQLite before applying migration
0007 (after 0006_attribute_digest). Existing matches remain unassigned. Rolling
back 0007 loses case assignments, cases and all timeline entries.

Correspondence generation (OB-09) is not part of this change.

## 0.1 — Exposure inventory (release candidate)

This release consolidates OB-01 through OB-06. It is intended for local, manually controlled exposure assessment. No release tag or distribution is implied by these notes.

### Included

- Local Django authentication and trusted administrator provisioning of ordinary accounts.
- One current profile per account and typed, optionally labeled personal data attributes.
- Manual creation of multiple exposure matches for a URL, without fetching it, and duplicate protection.
- A paginated match inventory with URL, Site, Type, Validation and Removal filters, plus scoped details and a shared resource editor.
- Individual and bulk manual validation, direct thumbs-up/down confirmation of discoveries in the list, removal/reopening with required action notes, and confirmed deletion.
- Shared Bootstrap layout, forms, tables, dropdown filters and Profile/Matches navigation. Cases is intentionally disabled.
- A checked SQLite backup/restore procedure and integrated release regression tests.

### Upgrade and data

Use [OPERATIONS.md](OPERATIONS.md) to back up the existing database before upgrading and to run the actual pending migrations. Migration 0005 adds the Resource and Match tables. OB-05 and OB-06 introduce no further schema changes. The snapshot utility restores only to a new file, leaving existing databases intact.

### Limitations

This version is local development only, using the loopback-bound Django development server. SQLite and its backups are not encrypted by default. Accounts and profiles are provisioned manually; one account has one current profile. Case grouping/event timelines and correspondence are deferred to 0.2. Automated fetching, discovery, network integrations and scheduled checking are not part of 0.1. No request is sent to recorded exposure URLs.

### Release gate

- Run the automated and operational checks in [OPERATIONS.md](OPERATIONS.md).
- Complete desktop/mobile visual review and independent acceptance before tagging a release.
- See OB-06 in [BACKLOG.md](BACKLOG.md) for the actual verification results and any remaining checks.
