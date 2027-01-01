FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

RUN groupadd --gid 10001 oblivio \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin oblivio \
    && mkdir -p /data /app/staticfiles \
    && chown oblivio:oblivio /data /app/staticfiles

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY manage.py LICENSE ./
COPY config/ config/
COPY oblivio/ oblivio/
COPY templates/ templates/
COPY static/ static/
COPY docker-entrypoint.sh /usr/local/bin/oblivio-entrypoint

USER 10001:10001
# Build-only placeholder; runtime still requires a secret.
RUN DJANGO_DEBUG=true DJANGO_SECRET_KEY=collectstatic-build-only \
    DATABASE_PATH=/data/db.sqlite3 python manage.py collectstatic --noinput

EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/oblivio-entrypoint"]
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--error-logfile", "-", "config.wsgi:application"]
