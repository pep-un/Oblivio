import logging
import os
import subprocess
import sys
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.log import SafeDjangoFormatter


class ModelTests(TestCase):
    def test_only_foundation_user_model_exists(self):
        self.assertEqual(
            [model.__name__ for model in apps.get_app_config("oblivio").get_models()],
            ["User"],
        )
        self.assertEqual(settings.AUTH_USER_MODEL, "oblivio.User")

    def test_authentication_account_persists_hashed_password(self):
        user = get_user_model().objects.create_user(
            username="synthetic", password="synthetic-test-password"
        )
        user.refresh_from_db()
        self.assertNotEqual(user.password, "synthetic-test-password")
        self.assertTrue(user.check_password("synthetic-test-password"))


@override_settings(OBLIVIO_SOURCE_URL="https://example.org/source")
class FoundationViewTests(SimpleTestCase):
    def test_page_and_local_stylesheet(self):
        response = self.client.get(reverse("oblivio:foundation"))
        self.assertContains(response, "Corresponding source code")
        self.assertContains(response, "https://example.org/source")
        self.assertContains(response, "/static/vendor/bootstrap/bootstrap.min.css")
        self.assertNotContains(response, "cdn.jsdelivr.net")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNotNone(finders.find("vendor/bootstrap/bootstrap.min.css"))

    def test_invalid_host_is_rejected(self):
        response = self.client.get("/", HTTP_HOST="invalid.example")
        self.assertEqual(response.status_code, 400)


class ConfigurationTests(SimpleTestCase):
    """Import fresh settings in a subprocess so environment cases are isolated."""

    def check_configuration(self, expression="print(settings.DEBUG)", **overrides):
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("DJANGO_")
            and key not in {"DATABASE_PATH", "TIME_ZONE", "OBLIVIO_SOURCE_URL"}
        }
        env.update(
            DJANGO_SETTINGS_MODULE="config.settings",
            DJANGO_SECRET_KEY="test-only-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef",
        )
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        return subprocess.run(
            [sys.executable, "-c", f"from django.conf import settings; {expression}"],
            cwd=Path(__file__).resolve().parents[2],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_no_outbound_email_backend(self):
        result = self.check_configuration(
            'assert settings.EMAIL_BACKEND == "django.core.mail.backends.dummy.EmailBackend"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_local_settings_load(self):
        self.assertEqual(self.check_configuration().returncode, 0)

    def test_missing_secrets_fail(self):
        for secret in (None, "", "   "):
            with self.subTest(secret_configured=bool(secret)):
                result = self.check_configuration(DJANGO_SECRET_KEY=secret)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("DJANGO_SECRET_KEY", result.stderr)

    def test_invalid_settings_fail_closed(self):
        for name, value in (
            ("TIME_ZONE", "Not/AZone"),
            ("DATABASE_PATH", ":memory:"),
            ("OBLIVIO_SOURCE_URL", "javascript:alert(1)"),
        ):
            with self.subTest(name=name, value=value):
                result = self.check_configuration(**{name: value})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)

    def test_loopback_development_settings(self):
        result = self.check_configuration(
            "assert settings.DEBUG; "
            "assert settings.ALLOWED_HOSTS == ['localhost', '127.0.0.1', '[::1]']; "
            "assert not settings.SECURE_SSL_REDIRECT"
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class LoggingTests(SimpleTestCase):
    def test_framework_record_omits_request_details(self):
        record = logging.LogRecord(
            "django.request", logging.ERROR, __file__, 1,
            "private path /secret?value=example", (), None,
        )
        record.status_code = 500
        formatted = SafeDjangoFormatter().format(record)
        self.assertEqual(formatted, "ERROR django.request status=500")
