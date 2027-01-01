import os
import subprocess
import sys
from pathlib import Path

from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from oblivio.models import Match, Profile, ProfileAttribute, Resource

class ModelTests(TestCase):
    def test_only_models_in_current_backlog_scope_exist(self):
        self.assertEqual(
            [model.__name__ for model in apps.get_app_config("oblivio").get_models()],
            ["User", "Profile", "ProfileAttribute", "Resource", "Match"],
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
class FoundationViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="foundation-test")

    def test_page_and_local_stylesheet(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("oblivio:foundation"), follow=True)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/matches.html")
        self.assertEqual(response.redirect_chain, [(reverse("oblivio:match-list"), 302)])
        self.assertContains(response, "Corresponding source code")
        self.assertContains(response, "https://example.org/source")
        self.assertContains(response, "/static/vendor/bootstrap/bootstrap.min.css")
        self.assertContains(response, "/static/vendor/bootstrap-icons/bootstrap-icons.min.css")
        self.assertNotContains(response, "cdn.jsdelivr.net")
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIsNotNone(finders.find("vendor/bootstrap/bootstrap.min.css"))

    def test_main_and_navigation_use_fluid_ten_column_layout(self):
        login = self.client.get(reverse("login"))
        self.assertContains(login, '<main class="container-fluid col-12 col-lg-10 mx-auto py-5">')
        self.assertContains(login, '<article class="w-100 bg-body border rounded-3 p-4 p-md-5">')
        self.assertNotContains(login, 'max-width: 42rem')
        self.client.force_login(self.user)
        for route in ("oblivio:match-list", "oblivio:profile", "oblivio:match-create"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertContains(response, '<main class="container-fluid col-12 col-lg-10 mx-auto ')
                self.assertContains(response, '<nav class="container-fluid col-12 col-lg-10 mx-auto ')
                self.assertContains(response, '<article class="w-100')
                self.assertNotContains(response, 'max-width: 72rem')
                self.assertNotContains(response, 'max-width: 42rem')

    def test_navigation_is_only_rendered_for_authenticated_users(self):
        login = self.client.get(reverse("login"))
        self.assertNotContains(login, 'aria-label="Main navigation"')
        self.assertNotContains(login, 'class="nav-link disabled"')

    def test_navigation_highlights_current_section_and_keeps_cases_disabled(self):
        self.client.force_login(self.user)
        profile = Profile.objects.create(owner=self.user, display_name="Navigation test")
        attribute = ProfileAttribute.objects.create(profile=profile, kind="alias", value="Synthetic")
        resource = Resource.objects.create(profile=profile, url="https://nav.example/")
        match = Match.objects.create(
            resource=resource, attribute=attribute,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE, validation_at=timezone.now(),
        )
        profile_url = reverse("oblivio:profile")
        matches_url = reverse("oblivio:match-list")
        for section, routes in (
            ("profile", [("profile", []), ("profile-edit", []), ("profile-delete", []),
                         ("attribute-create", []), ("attribute-edit", [attribute.pk]),
                         ("attribute-delete", [attribute.pk])]),
            ("matches", [("match-list", []), ("match-create", []), ("match-detail", [match.pk]),
                         ("resource-edit", [resource.pk]), ("match-resolution", [match.pk]),
                         ("match-delete", [match.pk])]),
        ):
            for name, args in routes:
                with self.subTest(route=name):
                    response = self.client.get(reverse(f"oblivio:{name}", args=args))
                    self.assertEqual(response.status_code, 200)
                    for label, url in (("Profile", profile_url), ("Matches", matches_url)):
                        active = label.lower() == section
                        attrs = 'class="nav-link active" aria-current="true"' if active else 'class="nav-link"'
                        self.assertContains(response, f'<a href="{url}" {attrs}>{label}</a>', html=True)
                    self.assertContains(response, 'aria-current="true"', count=1)
                    self.assertContains(response, '<button type="button" class="nav-link disabled" disabled title="Available in release 0.2">Cases</button>', html=True)
        self.assertEqual(self.client.get("/cases/").status_code, 404)

    def test_action_styles_preserve_button_sizes(self):
        css_path = finders.find("oblivio.css")
        self.assertIsNotNone(css_path)
        css = Path(css_path).read_text()
        self.assertNotIn("mask-image", css)
        self.assertIn(".oblivio-action", css)
        self.assertIn("inline-size: 10rem", css)
        self.assertIn(".btn-group-sm > .btn", css)
        self.assertIn("inline-size: 2rem", css)

    def test_local_bootstrap_icons_and_license(self):
        css_path = finders.find("vendor/bootstrap-icons/bootstrap-icons.min.css")
        self.assertIsNotNone(css_path)
        css = Path(css_path).read_text()
        self.assertIn("@font-face", css)
        self.assertIn("font-family:bootstrap-icons", css)
        for name in ("pencil", "trash", "plus-lg", "chevron-down"):
            self.assertIn(f".bi-{name}::before", css)
        for extension, signature in (("woff2", b"wOF2"), ("woff", b"wOFF")):
            font = f"fonts/bootstrap-icons.{extension}"
            self.assertIn(f'url("{font}?', css)
            font_path = finders.find(f"vendor/bootstrap-icons/{font}")
            self.assertIsNotNone(font_path)
            self.assertEqual(Path(font_path).read_bytes()[:4], signature)
        self.assertIsNotNone(finders.find("vendor/bootstrap-icons/LICENSE"))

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

    def test_default_timezone_is_utc(self):
        result = self.check_configuration(
            'assert settings.TIME_ZONE == "UTC" and settings.USE_TZ'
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


class WidgetTests(SimpleTestCase):
    def test_filter_widget_renders_fields_from_any_filter_form(self):
        class ExampleFilterForm(forms.Form):
            category = forms.ChoiceField(choices=(("first", "First"),))
            status = forms.ChoiceField(choices=(("open", "Open"),))

        html = render_to_string("widgets/filters.html", {
            "filter": {"form": ExampleFilterForm()},
            "filter_url": "/example/",
            "filter_label": "Filter examples",
        })
        self.assertIn('<details class="dropdown filter-dropdown d-inline-block">', html)
        self.assertIn('<summary class="btn btn-outline-secondary dropdown-toggle">', html)
        self.assertIn('class="dropdown-menu filter-panel shadow-sm p-3 mt-1"', html)
        self.assertIn('action="/example/"', html)
        self.assertIn('aria-label="Filter examples"', html)
        self.assertIn('>Apply</button>', html)
        self.assertIn('>Clear</a>', html)
        self.assertNotIn('text-bg-primary ms-1', html)
        self.assertIn('name="category"', html)
        self.assertIn('name="status"', html)
        self.assertIn('href="/example/"', html)
        self.assertNotIn('name="kind"', html)
        self.assertNotIn('name="active"', html)


    def test_filter_widget_counts_valid_visible_filters_including_zero(self):
        class ExampleFilterForm(forms.Form):
            category = forms.ChoiceField(
                choices=(("", "All"), ("first", "First")), required=False, initial="first"
            )
            status = forms.TypedChoiceField(
                choices=(("", "All"), ("false", "Inactive")), required=False,
                coerce=lambda value: value == "true",
            )
            quantity = forms.IntegerField(required=False)
            sort = forms.CharField(widget=forms.HiddenInput, required=False)

        form = ExampleFilterForm({
            "category": "first", "status": "false", "quantity": "0", "sort": "name",
        })
        html = render_to_string("widgets/filters.html", {
            "filter": {"form": form},
            "filter_url": "/example/",
            "filter_label": "Filter examples",
        })
        self.assertIn(
            '<span class="badge rounded-pill text-bg-primary ms-1">3'
            '<span class="visually-hidden"> active filters</span></span>', html
        )
        self.assertNotIn(' open>', html)
