# Deployment notes

The current foundation is intended for local development. Do not expose the debug
configuration to a network. Before remote use, complete the security checks in
[ARCHITECTURE.md](ARCHITECTURE.md#6-security-and-deployment).

## Configuration

| Environment variable | Purpose |
|---|---|
| DJANGO_DEBUG | Strict true/false, default false. Debug is for isolated loopback development only. |
| DJANGO_SECRET_KEY | Required even in development; use a random stable secret (50+ characters for production). |
| DJANGO_ALLOWED_HOSTS | Explicit comma-separated hostnames/IPs; no wildcard or port. Required in production. |
| DATABASE_PATH | Persistent SQLite file; /data/db.sqlite3 in the Compose example. |
| TIME_ZONE | IANA timezone; default Europe/Paris. |
| DJANGO_TRUST_PROXY_HTTPS | False by default; enable only behind a trusted reverse proxy that strips incoming X-Forwarded-Proto and supplies its own. |
| DJANGO_HSTS_INCLUDE_SUBDOMAINS / DJANGO_HSTS_PRELOAD | False by default. Enable only after verifying ownership and HTTPS readiness of all affected hosts and understanding preload consequences. |
| OBLIVIO_SOURCE_URL | HTTPS link to corresponding software source. Set it to the exact deployed version's accessible source, including modifications. |

Production uses DEBUG=false, HTTPS redirection, secure session/CSRF cookies,
HSTS for the deployed hostname, no-referrer and no-store for dynamic pages.
Use a TLS-terminating reverse proxy, preserving the public Host and removing
untrusted forwarded headers. Keep the application listener accessible only to
the proxy; configure login rate limiting before exposing the administration
interface. Do not enable HSTS across unrelated subdomains just to silence checks.
The Django deployment check can report W005 and W021 for this explicit HSTS
policy; review these warnings for the actual host.

## Persistence and local assets

Compose maps a named volume to /data and publishes the application on loopback.
Use encrypted host storage/backups and restrict access to the Docker socket and
volume. A pre-existing or bind-mounted data directory must be writable by
UID/GID 10001. SQLite is not encrypted by the application. Do not share the
database between replicas or place it on a network filesystem.

The image collects static files at build time (using a build-only placeholder,
not a runtime secret). WhiteNoise serves local assets under Gunicorn; installed
Python package dependencies and the Bootstrap stylesheet are pinned. The base
Python image follows the 3.12 security-patched image stream; rebuild periodically
and review dependency updates. See [third-party notices](THIRD_PARTY_NOTICES.md).

## Verification

Run the project checks in [CONTRIBUTING.md](CONTRIBUTING.md#testing-strategy).
For an isolated Docker smoke test, from the repository root:

```sh
sh scripts/smoke-docker.sh
```

This creates its own temporary image, container and volume, verifies non-root
execution, migrations, local stylesheet delivery and SQLite persistence across
container replacement, then removes only those temporary resources. It does not
use the project's .env or existing data.

## Upgrades and backups

Before upgrading, stop the application and take a protected backup. For a live
SQLite backup, use SQLite's backup API rather than copying an active database
file. Test restoration on a disposable volume before production operation.
Migrations run when the container starts and failures prevent Gunicorn startup.
Full backup/restore acceptance is part of the 0.1 release gate (OB-06).
