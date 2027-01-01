#!/bin/sh
# Exercise a disposable deployment without reading .env or an existing volume.
set -eu
id="oblivio-smoke-$$-$(date +%s)"
image="$id:local"
volume="$id-data"
container="$id-web"
cleanup() {
    docker rm -f "$container" >/dev/null 2>&1 || true
    docker volume rm "$volume" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 1' INT TERM
docker build --tag "$image" .
docker volume create "$volume" >/dev/null
start() {
    docker run -d --name "$container" -v "$volume:/data" \
        -e DJANGO_DEBUG=true -e DJANGO_SECRET_KEY=disposable-smoke-secret \
        -e DJANGO_ALLOWED_HOSTS=localhost -e DATABASE_PATH=/data/db.sqlite3 \
        "$image" >/dev/null
    for attempt in $(seq 1 30); do
        if docker exec "$container" python -c \
            'from urllib.request import urlopen; assert b"Oblivio" in urlopen("http://localhost:8000/", timeout=1).read()' \
            >/dev/null 2>&1; then
            return
        fi
        sleep 1
    done
    echo "Container failed to become ready." >&2
    return 1
}
start
test "$(docker exec "$container" id -u)" = 10001
docker exec "$container" python -c \
    'from urllib.request import urlopen; assert "text/css" in urlopen("http://localhost:8000/static/vendor/bootstrap/bootstrap.min.css").headers["Content-Type"]'
docker exec "$container" python manage.py shell -c \
    'from django.contrib.auth import get_user_model; get_user_model().objects.create_user(username="synthetic-smoke", password=None)'
docker rm -f "$container" >/dev/null
start
docker exec "$container" python manage.py shell -c \
    'from django.contrib.auth import get_user_model; assert get_user_model().objects.filter(username="synthetic-smoke").exists()'
echo "Docker smoke checks passed."
