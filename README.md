# Oblivio

**Know your digital footprint. Take control of your personal data.**

Oblivio is an open-source, self-hosted application for identifying where personal data is publicly exposed and managing requests for its erasure. It brings exposure records, removal efforts and their outcomes into a single private workspace.

Oblivio is intended for individuals who want a clearer picture of their online presence without entrusting their personal information to another hosted monitoring platform.

## Principles

- Self-hosted and privacy-oriented.
- Human-controlled assessment of exposures and removal requests.
- A simple, auditable application rather than a collection of external services.

Oblivio is in development. It does not guarantee discovery of every exposure or erasure of data from the internet.

## Documentation

- [Functional specifications](SPECIFICATIONS.md)
- [Technical architecture](ARCHITECTURE.md)
- [Development backlog](BACKLOG.md)
- [Local operation and SQLite backup/restore](OPERATIONS.md)
- [Release notes](RELEASE_NOTES.md)
- [Contributing](CONTRIBUTING.md)

## License

Oblivio is licensed under the [GNU Affero General Public License v3.0](LICENSE) (SPDX: [AGPL-3.0-only](https://spdx.org/licenses/AGPL-3.0-only.html)).

## Local development

The project currently provides authentication, profile management, manual match creation,
a resource-grouped match inventory with quick filters, dedicated match details/editing and shared resource editing.
The inventory supports URL, site, type, validation and removal filters, manual resolution/reopening
and confirmed match deletion. Cases group matches, track erasure actions and generate
plain-text erasure request and reminder drafts for manual copying. Python 3.12+ is required.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export DJANGO_SECRET_KEY="$(python -c 'from secrets import token_urlsafe; print(token_urlsafe(64))')"
python manage.py migrate
python manage.py runserver 127.0.0.1:8000 --noreload
```

Open http://127.0.0.1:8000. Use the development server on loopback only.
SQLite stores the database at `db.sqlite3` by default; set
`DATABASE_PATH` to use another local file (its parent directory must exist).
Keep the generated secret private and stable across sessions if needed.
Run Django commands from the repository root. After updating an existing checkout,
make a verified backup first (see [OPERATIONS.md](OPERATIONS.md)), then rerun
`pip install -r requirements.txt` and `python manage.py migrate --noinput` to install
the pinned extensions and apply pending migrations.
The application serves Bootstrap CSS and Bootstrap Icons locally; tables,
forms and filters are rendered server-side without JavaScript.

After updating from OB-03, run `python manage.py migrate` to create the Resource
and Match tables. The migration is additive. The home page redirects to the match
list at `/matches/`. The authenticated header includes Profile, Matches and Cases navigation. Choose **Add matches**,
enter an HTTP(S) URL and select one or more active attributes; optionally add notes.
The application records the URL without contacting the website and skips existing matches.
After submission it returns to the list; raw attribute values and notes are not shown there.
Review discoveries in the inventory or edit a resource in pages of 100 selectable attributes.
Save before changing pages. URL changes and "Apply to all" affect every page.
Before upgrading an existing database, see the [migration precautions](OPERATIONS.md#upgrading-through-migration-0006_attribute_digest).
Changing the URL clears removal dates and resets unchanged validations. Unchecking
a linked attribute permanently deletes its match after confirmation. See [F02](SPECIFICATIONS.md)
for the full review workflow.

### Cases and activity

Back up an existing SQLite database before running migrations. Migration 0007
follows 0006_attribute_digest and preserves existing matches as unassigned.
Open **Cases** to create a case or select matches, saving before changing pages.
Detach a match before assigning it to another case. Resolve the case manually
once all discoveries have been reviewed and every positive match marked removed;
at least one positive is required. Loss of eligibility reopens the case.

Use **Record action** for comments and past communications. Nothing is sent.
Add a new comment to correct the record. The timeline also tracks grouping,
validation, removal and resolution changes. Deleting a case permanently deletes
its timeline, including private comments, but preserves its matches.

To run the checks from the repository root:

```sh
python -m pip install -r requirements-dev.txt
ruff check .
pip-audit -r requirements.txt
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

GitHub Actions runs these checks on pull requests and pushes to main.

## Accounts

Create the first trusted administrator locally:

```sh
python manage.py createsuperuser
```

Sign in at http://127.0.0.1:8000/admin/ to create ordinary user accounts.
Leave staff and superuser privileges disabled for ordinary users. Users can
then sign in at http://127.0.0.1:8000/accounts/login/ and open Profile
to create and manage their personal data attributes. No public sign-up,
password-reset email or default account is provided.
