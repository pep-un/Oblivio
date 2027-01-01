"""Operational tests: disposable persistent databases and the operator snapshot command."""

import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class SQLiteSnapshotTests(SimpleTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.database = self.directory / "live.sqlite3"
        self.backup = self.directory / "backup.sqlite3"
        self.restored = self.directory / "restored.sqlite3"

    def run_python(self, *args, database=None, success=True):
        env = os.environ | {
            "DJANGO_SECRET_KEY": "synthetic-release-snapshot-secret",
            "DATABASE_PATH": str(database or self.database),
            "TIME_ZONE": "UTC",
        }
        result = subprocess.run(
            [sys.executable, *map(str, args)], cwd=settings.BASE_DIR,
            env=env, capture_output=True, text=True, timeout=60,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    def snapshot(self, source, destination, **kwargs):
        return self.run_python("scripts/sqlite_snapshot.py", source, destination, **kwargs)

    def test_fresh_migration_restart_backup_and_restore_preserve_records(self):
        self.run_python("manage.py", "migrate", "--noinput")
        self.run_python("manage.py", "shell", "-c", """
from datetime import datetime, timezone
from django.contrib.auth import get_user_model
from oblivio.models import Match, Profile, ProfileAttribute, Resource
user = get_user_model().objects.create_user(username="snapshot-user", password="synthetic-snapshot-password")
profile = Profile.objects.create(owner=user, display_name="Snapshot profile")
attribute = ProfileAttribute.objects.create(profile=profile, kind="alias", value="Snapshot alias", label="Synthetic")
resource = Resource.objects.create(profile=profile, url="https://snapshot.example/")
when = datetime(2026, 1, 1, tzinfo=timezone.utc)
Match.objects.create(resource=resource, attribute=attribute, notes="Original snapshot note",
                     validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE, validation_at=when, resolved_at=when)
""")
        verify = """
from datetime import datetime, timezone
from django.test import Client
from oblivio.models import Match, Profile, ProfileAttribute, Resource
client = Client(HTTP_HOST="localhost")
response = client.post("/accounts/login/", {"username": "snapshot-user", "password": "synthetic-snapshot-password"})
assert response.status_code == 302 and response.url == "/matches/"
assert client.get("/matches/").status_code == 200
assert client.get("/profile/").status_code == 200
assert Profile.objects.get().display_name == "Snapshot profile"
assert ProfileAttribute.objects.get().label == "Synthetic"
assert Resource.objects.get().url == "https://snapshot.example/"
match = Match.objects.get()
assert match.attribute.value == "Snapshot alias"
assert match.validation_status == Match.ValidationStatus.CONFIRMED_POSITIVE
assert match.validation_at == match.resolved_at == datetime(2026, 1, 1, tzinfo=timezone.utc)
assert match.notes == "Original snapshot note"
assert b"Original snapshot note" in client.get(f"/matches/{match.pk}/").content
"""
        # A new Django process verifies the on-disk database, not an in-memory connection.
        self.run_python("manage.py", "shell", "-c", verify)
        self.snapshot(self.database, self.backup)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.backup.stat().st_mode), 0o600)

        # The operator keeps the original database and restores to a different file.
        self.run_python("manage.py", "shell", "-c",
                        'from oblivio.models import Match; Match.objects.update(notes="Later change")')
        self.snapshot(self.backup, self.restored)
        self.run_python("manage.py", "migrate", "--check", database=self.restored)
        self.run_python("manage.py", "check", database=self.restored)
        self.run_python("manage.py", "shell", "-c", verify, database=self.restored)
        with closing(sqlite3.connect(self.database)) as origin:
            self.assertEqual(origin.execute("SELECT notes FROM oblivio_match").fetchone(), ("Later change",))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.restored.stat().st_mode), 0o600)

    def test_snapshot_refuses_overwrite_missing_source_and_invalid_data(self):
        missing = self.directory / "missing.sqlite3"
        self.snapshot(missing, self.backup, success=False)
        self.assertFalse(missing.exists())
        self.assertFalse(self.backup.exists())

        with closing(sqlite3.connect(self.database)) as origin:
            origin.execute("CREATE TABLE django_migrations (id INTEGER PRIMARY KEY)")
            origin.commit()
        self.backup.write_bytes(b"Existing private backup")
        self.snapshot(self.database, self.backup, success=False)
        self.assertEqual(self.backup.read_bytes(), b"Existing private backup")
        original = self.database.read_bytes()
        self.snapshot(self.database, self.database, success=False)
        self.assertEqual(self.database.read_bytes(), original)
        sidecar = Path(f"{self.restored}-wal")
        sidecar.write_bytes(b"Existing sidecar")
        self.snapshot(self.database, self.restored, success=False)
        self.assertFalse(self.restored.exists())
        self.assertEqual(sidecar.read_bytes(), b"Existing sidecar")
        sidecar.unlink()

        invalid = self.directory / "invalid.sqlite3"
        invalid.write_bytes(b"Not a SQLite database")
        self.snapshot(invalid, self.restored, success=False)
        self.assertFalse(self.restored.exists())
        with closing(sqlite3.connect(self.database)) as origin:
            # SQLite permits inconsistent writes when foreign keys are disabled.
            origin.execute("PRAGMA foreign_keys=OFF")
            origin.executescript("""
                CREATE TABLE parent(id INTEGER PRIMARY KEY);
                CREATE TABLE child(parent_id INTEGER REFERENCES parent(id));
                INSERT INTO child VALUES(42);
            """)
        self.snapshot(self.database, self.restored, success=False)
        self.assertFalse(self.restored.exists())
        self.assertTrue(self.database.exists())

    def test_snapshot_includes_committed_wal_data(self):
        with closing(sqlite3.connect(self.database)) as origin:
            self.assertEqual(origin.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            origin.execute("PRAGMA wal_autocheckpoint=0")
            origin.executescript("CREATE TABLE django_migrations (id INTEGER PRIMARY KEY); "
                                 "CREATE TABLE synthetic (value TEXT); INSERT INTO synthetic VALUES ('Committed');")
            origin.commit()
            self.assertTrue(Path(f"{self.database}-wal").exists())
            self.snapshot(self.database, self.backup)
            with closing(sqlite3.connect(self.backup)) as copy:
                self.assertEqual(copy.execute("SELECT value FROM synthetic").fetchone(), ("Committed",))
                self.assertEqual(copy.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(copy.execute("PRAGMA foreign_key_check").fetchall(), [])
