# Local operation (0.1)

Oblivio 0.1 is a local exposure inventory with independent accounts and one current profile per account. It uses Django's development server and a persistent SQLite database. Do not expose this server to the network. The instructions below assume a POSIX shell and that commands run from the repository root in the project's activated virtual environment.

## Install, start and stop

Follow [README.md](README.md) to create the Python 3.12+ virtual environment and install the pinned requirements. For a new installation, set a private file-creation mask, create a private local data directory, and choose a database path:

```sh
umask 077
mkdir -p data
chmod 700 data
export DATABASE_PATH="$PWD/data/oblivio.sqlite3"
export DJANGO_SECRET_KEY="$(python -c 'from secrets import token_urlsafe; print(token_urlsafe(64))')"
python manage.py migrate --noinput
python manage.py createsuperuser
python manage.py check
python manage.py runserver 127.0.0.1:8000 --noreload
```

Open http://127.0.0.1:8000. Provision ordinary accounts in the native Admin using the trusted administrator. Do not grant staff or superuser privileges to ordinary accounts. Create the first profile and personal data attributes after signing in.

For an existing installation, retain its current `DATABASE_PATH` (default: `db.sqlite3` in the repository root). Do not point Django at a new database by accident. Use the same non-empty secret key on subsequent starts; preserve it in a private local configuration or secret manager, not in Git, a shared shell history or a backup alongside the database. Keep the optional `TIME_ZONE` set to a valid IANA timezone; it defaults to UTC. Stop the server with Ctrl+C and confirm all processes using the database are stopped before maintenance. Restart with the same environment and database path.

Only use the local development settings on a trusted device. DEBUG is enabled; never bind to `0.0.0.0`, set wildcard hosts, forward the port or expose it through a proxy. The standard Django access log may contain request paths and filter query strings. Do not share logs or screenshots containing personal data. Store the database in a private directory on protected storage. SQLite does not encrypt data or backups by default; use operating-system access controls and encryption where appropriate.

## Upgrade an existing installation

1. Stop all application processes. Identify the existing database and make a verified backup as below before changing code or dependencies.
2. Update the checkout to the intended reviewed version. Activate its environment and run:

```sh
pip install -r requirements.txt
python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py migrate --check
python manage.py check
```

Migration 0005 adds the Resource and Match tables for existing 0.1 installations predating OB-04. Earlier migrations are retained; do not delete, merge or fake applied migrations. If a match page reports a missing SQLite table, check that the correct database is selected and run the actual pending migrations. Never delete the database to fix a migration error. If a migration fails, preserve the original, inspect the error privately and recover from the verified backup if necessary.

3. Restart on loopback. Sign in, open Profile and Matches, and check that existing data, notes and validation/removal states remain present.

## Backup and restore SQLite

The database contains all accounts (including password hashes and sessions), profiles, personal data and matches. Treat copies as sensitive as the original. Back up the entire database before upgrades or other maintenance. Keep backups private, preferably on separately protected storage, and choose a retention policy that also accounts for deleted personal data. Do not commit any database or backup.

Use the bundled standalone script, which uses the Python standard-library SQLite backup API. The destination must be a **new** file; existing files and SQLite sidecars are rejected. It verifies database integrity and foreign keys before reporting success, using owner-only file permissions on POSIX. It does not open Django, migrate data, overwrite existing files or require a separate package. Do not replace it with a raw copy of a running SQLite database: committed changes can still be in its WAL file.

### Create a snapshot

Stop Oblivio and all other writers. From the repository root, with the same environment as the application:

```sh
umask 077
mkdir -p backups
chmod 700 backups
DB="${DATABASE_PATH:-$PWD/db.sqlite3}"
SNAPSHOT="$PWD/backups/oblivio-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
python scripts/sqlite_snapshot.py "$DB" "$SNAPSHOT"
```

The expected result is `Snapshot created; SQLite integrity and foreign key checks passed.` A failure is not a valid backup; resolve the problem and choose a new destination. Keep the snapshot and the original database. The script copies committed SQLite content including committed WAL data, but stopping the writers makes the point of recovery unambiguous. Record the source version and backup location in your private operating notes.

### Verify or restore a snapshot

Keep all application processes stopped. Set `SNAPSHOT` to the chosen existing backup path from the previous step. Restore to a new path rather than overwriting the running database:

```sh
umask 077
mkdir -p data
chmod 700 data
RESTORED="$PWD/data/restored-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
python scripts/sqlite_snapshot.py "$SNAPSHOT" "$RESTORED"
DATABASE_PATH="$RESTORED" python manage.py check
DATABASE_PATH="$RESTORED" python manage.py migrate --check
DATABASE_PATH="$RESTORED" python manage.py runserver 127.0.0.1:8000 --noreload
```

If the migration check reports pending migrations, use the matching code version or perform the documented upgrade on the **restored copy** before starting. Never use a database from a newer unsupported schema with older code.

Sign in with an expected account and verify the profile name, attributes, match URLs, validation/removal dates and notes. Test account isolation if more than one account exists. Confirm that the data matches the intended recovery point. If verification fails, stop and retain the original and the backup unchanged.

After successful verification, stop the test server, set the persistent `DATABASE_PATH` configuration to the restored file and start normally. To roll back, stop the server and select the original database and compatible code. Keep the original until the restored instance is accepted; remove old copies only according to your retention policy. Restore rehearsals should never overwrite or modify the original database. A snapshot check is not a substitute for a successful login and application-level restore rehearsal.

## Release verification checklist

Run on disposable synthetic data only:

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

- Start on loopback with a fresh migrated database; verify the local Bootstrap CSS, icons and font load.
- Sign in as an ordinary account; create a profile and three attributes. Add one URL with all three attributes selected. Check three discovered matches; repeat without duplicates.
- Inspect detail and resource edit pages. Use the thumbs-up/down buttons beside Discovered to validate one positive and one negative directly in the inventory; verify Mark removed is disabled when not applicable, mark the positive removed, reopen it with a note, filter by URL/site/type/validation/removal and confirm deletion of an individual match.
- Verify that another ordinary account cannot view or mutate the first account's records. Authentication, CSRF and escaping are covered by automated tests; use only synthetic values.
- Stop and restart with the same database. Snapshot and restore to a new filename; repeat the login and data checks.
- Review header, forms, filter dropdown and responsive tables visually on desktop and narrow viewport. Cases remains disabled until 0.2.
- Record actual results and outstanding checks in the review. Do not tag or publish a release before approval.

See [ARCHITECTURE.md](ARCHITECTURE.md), [BACKLOG.md](BACKLOG.md), [RELEASE_NOTES.md](RELEASE_NOTES.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

### Upgrading through migration 0006_attribute_digest

Back up SQLite before migrating. Migration 0006 preserves the original attribute values and indexes a SHA-256 digest of the normalized value per profile and type. Treat these deterministic digests as private data. If a blank or equivalent attribute is detected, the migration rolls back and reports its ID. Review the affected records and their linked history on the previous release, resolve the conflict without discarding history, then retry. No automatic merging or deletion occurs.

### Upgrading through migration 0007_case_match_case_event_and_more

After making a verified backup and applying 0006_attribute_digest, apply 0007
with `python manage.py migrate --noinput`. Existing matches, notes and
validation/removal states remain unchanged; their new case reference is null.
Reversing 0007 deletes cases, membership and all case events (including private
comments). Do not reverse it on a live database without a verified backup.
Check the Cases list, attaching/detaching, resolution/reopening and timeline on
a disposable copy before upgrading a database containing real personal data.
