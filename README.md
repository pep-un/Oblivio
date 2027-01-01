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
- [Contributing](CONTRIBUTING.md)

## License

Oblivio is licensed under the [GNU Affero General Public License v3.0](LICENSE) (SPDX: [AGPL-3.0-only](https://spdx.org/licenses/AGPL-3.0-only.html)).

## Local development

The project currently provides the foundation only; exposure inventory screens
are not implemented yet. Python 3.12+ is required.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export DJANGO_SECRET_KEY="$(python -c 'from secrets import token_urlsafe; print(token_urlsafe(64))')"
cd src
python manage.py migrate
python manage.py runserver
```

Open http://127.0.0.1:8000. Use the development server on loopback only.
SQLite stores the database at `src/db.sqlite3` by default; set
`DATABASE_PATH` to use another local file (its parent directory must exist).
Keep the generated secret private and stable across sessions if needed.
All application code and assets are under `src/`.

To run the checks from `src/`:

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```
