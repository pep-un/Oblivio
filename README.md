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

## Run the development foundation

Oblivio currently provides the project foundation only; exposure inventory screens
are not implemented yet.

### Docker (local development)

Requirements: Docker Engine and Docker Compose.

```sh
cp .env.example .env
python -c 'from secrets import token_urlsafe; print(token_urlsafe(64))'
# Paste the generated value into DJANGO_SECRET_KEY in .env.
docker compose up --build -d
```

Open http://127.0.0.1:8000. The entrypoint applies migrations before Gunicorn
starts. The container runs as UID/GID 10001, uses one worker, and stores the
database in the named volume mounted at /data. Stop it with
`docker compose down` (do not use `-v` if you want to retain the database).

### Local Python development (Linux/macOS)

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
mkdir -p data
export DJANGO_DEBUG=true
export DJANGO_SECRET_KEY="$(python -c 'from secrets import token_urlsafe; print(token_urlsafe(64))')"
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
export DATABASE_PATH="$(pwd)/data/db.sqlite3"
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

The Python process reads environment variables directly; it does not automatically
load .env. Keep generated secrets stable across restarts and private. Use a
separate test environment for tests. See [deployment notes](DEPLOYMENT.md) for
production settings, persistence, and validation.
