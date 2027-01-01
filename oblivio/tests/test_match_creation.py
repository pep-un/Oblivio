from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from oblivio.forms import MatchCreateForm
from oblivio.models import Match, Resource

from .helpers import create_owner


class URLTests(SimpleTestCase):
    def test_canonical_variants(self):
        for source, expected in (
            ("HTTPS://EXAMPLE.ORG:443#fragment", "https://example.org/"),
            ("http://EXAMPLE.ORG:80", "http://example.org/"),
            ("https://BÜCHER.example/Ab?Z=1&a=2#top", "https://xn--bcher-kva.example/Ab?Z=1&a=2"),
            ("https://example.org:8443/path/%2f?a=1&a=2", "https://example.org:8443/path/%2f?a=1&a=2"),
            ("https://[2001:db8::1]:443/", "https://[2001:db8::1]/"),
            ("https://example.org?", "https://example.org/?"),
        ):
            with self.subTest(source=source):
                self.assertEqual(Resource.canonicalize_url(source), expected)

    def test_reject_ambiguous_urls(self):
        for url in (
            "", "example.org", "//example.org", "ftp://example.org/",
            "https://user:pass@example.org", "https://example.org\\@other.example",
            " https://example.org", "https://example.org/a\nb", "https://example.org/a\x00b",
            "https://example.org:", "https://example.org:65536", "https://example.org:abc",
            "https://", "https:///example.org", "https://[2001:db8::1]junk/",
            "https://example.org/%zz", "https://exa%6dple.org/", "https://example.org/" + "x" * 2048,
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValidationError):
                    Resource.canonicalize_url(url)


class MatchCreationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user, cls.profile = create_owner("match-owner", "Owner")
        cls.other, cls.foreign = create_owner("match-other", "Other")
        cls.attributes = [
            cls.profile.attributes.create(kind="email", value="personal@example.invalid"),
            cls.profile.attributes.create(kind="email", value="work@example.invalid", label="Work"),
            cls.profile.attributes.create(kind="alias", value="<script>synthetic</script>"),
        ]
        cls.inactive = cls.profile.attributes.create(kind="other", value="inactive synthetic", active=False)
        cls.foreign_attribute = cls.foreign.attributes.create(kind="other", value="foreign synthetic")

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("oblivio:match-create")
        self.ids = [attribute.pk for attribute in self.attributes]

    def submit(self, url="https://EXAMPLE.org:443#section", attributes=None, **data):
        return self.client.post(
            self.url, {"url": url, "attributes": self.ids if attributes is None else attributes,
                       "notes": "Synthetic note", **data}
        )

    def assert_empty(self):
        self.assertFalse(Resource.objects.exists())
        self.assertFalse(Match.objects.exists())

    def test_get_uses_shared_form_and_only_active_choices(self):
        response = self.client.get(self.url, {"profile": self.foreign.pk})
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "widgets/form.html")
        self.assertContains(response, 'type="checkbox"', count=3)
        self.assertContains(response, "Email: work@example.invalid (Work)")
        self.assertContains(response, "&lt;script&gt;synthetic&lt;/script&gt;")
        self.assertNotContains(response, "<script>")
        self.assertNotContains(response, "foreign synthetic")
        self.assertNotContains(response, "inactive synthetic")
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assert_empty()

    def test_create_three_with_no_network_and_duplicate_submission(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network forbidden")), patch(
            "socket.getaddrinfo", side_effect=AssertionError("network forbidden")
        ):
            response = self.submit(profile=self.foreign.pk, owner=self.other.pk)
            self.assertRedirects(response, reverse("oblivio:match-list"), fetch_redirect_response=False)
            page = self.client.get(reverse("oblivio:match-list"))
            self.assertContains(page, "Matches created: 3. Already existing: 0.")
            self.assertContains(page, "https://example.org/", count=3)
            self.assertContains(page, 'aria-label="Confirm discovered match"', count=3)
            resource = Resource.objects.get()
            self.assertEqual(resource.profile, self.profile)
            self.assertEqual(resource.url, "https://example.org/")
            self.assertEqual(resource.hostname, "example.org")
            self.assertEqual(Match.objects.count(), 3)
            self.assertEqual(set(Match.objects.values_list("attribute_id", flat=True)), set(self.ids))
            self.assertTrue(all(match.validation_status == Match.ValidationStatus.DISCOVERED and
                                match.notes == "Synthetic note" for match in Match.objects.all()))
            match = Match.objects.order_by("pk").first()
            now = timezone.now()
            Match.objects.filter(pk=match.pk).update(
                validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE, validation_at=now,
                resolved_at=now, notes="Original notes"
            )
            response = self.submit(url="https://example.org/", notes="Replacement")
            self.assertRedirects(response, reverse("oblivio:match-list"), fetch_redirect_response=False)
            self.assertContains(self.client.get(reverse("oblivio:match-list")), "Matches created: 0. Already existing: 3.")
            match.refresh_from_db()
            self.assertEqual(match.notes, "Original notes")
            self.assertEqual(match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
            self.assertEqual(match.resolved_at, now)
            self.assertEqual(match.validation_at, now)
            self.assertEqual(Match.objects.count(), 3)
            self.assertEqual(Resource.objects.count(), 1)

    def test_repeat_with_new_attribute_creates_only_missing_match(self):
        self.submit(attributes=self.ids[:1])
        self.submit(attributes=self.ids[:2], notes="Second note")
        self.assertEqual(Match.objects.count(), 2)
        self.assertEqual(Match.objects.get(attribute=self.attributes[0]).notes, "Synthetic note")
        self.assertEqual(Match.objects.get(attribute=self.attributes[1]).notes, "Second note")

    def test_invalid_urls_and_tampered_choices_create_nothing(self):
        for url, ids in (
            ("ftp://example.org", self.ids),
            ("https://example.org", []),
            ("https://example.org", [self.ids[0], self.foreign_attribute.pk]),
            ("https://example.org", [self.ids[0], self.inactive.pk]),
            ("https://example.org", [self.ids[0], 999999]),
        ):
            with self.subTest(url=url, ids=ids):
                response = self.submit(url, ids)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assert_empty()

    def test_empty_profile_and_no_active_choices_prompt_onboarding(self):
        self.client.force_login(get_user_model().objects.create_user(username="no-profile"))
        self.assertContains(self.client.get(self.url), "Create your profile before adding matches.")
        self.assertEqual(self.submit().status_code, 200)
        self.client.force_login(self.user)
        self.profile.attributes.update(active=False)
        self.assertContains(self.client.get(self.url), "Add or activate at least one")
        self.assertEqual(self.submit().status_code, 200)
        self.assert_empty()

    def test_login_csrf_and_no_get_mutation(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.submit().status_code, 302)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {"url": "https://example.org", "attributes": self.ids}).status_code, 403)
        client.get(self.url, {"url": "https://example.org", "attributes": self.ids})
        self.assert_empty()

    def test_form_normalizes_once_and_keeps_the_scheme_mandatory(self):
        for url in ("example.org", " https://example.org", "ftp://example.org"):
            form = MatchCreateForm({"url": url, "attributes": self.ids}, profile=self.profile)
            self.assertIn("url", form.errors)
        with patch.object(Resource, "canonicalize_url", wraps=Resource.canonicalize_url) as normalize:
            form = MatchCreateForm({"url": "https://BÜCHER.example", "attributes": self.ids}, profile=self.profile)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.instance.url, "https://xn--bcher-kva.example/")
            normalize.assert_called_once()

    def test_profile_rechecks_a_stale_bound_form(self):
        form = MatchCreateForm({"url": "https://example.org", "attributes": self.ids}, profile=self.profile)
        self.assertTrue(form.is_valid())
        self.profile.attributes.filter(pk=self.ids[1]).update(active=False)
        with self.assertRaises(ValidationError):
            self.profile.create_matches(url=form.cleaned_data["url"], attributes=form.cleaned_data["attributes"])
        self.assert_empty()
        with self.assertRaises(ValidationError):
            self.profile.create_matches(url="https://example.org", attributes=[self.foreign_attribute])
        self.assert_empty()

    def test_batch_creation_query_budget(self):
        attributes = [self.profile.attributes.create(kind="alias", value=f"test-{n}") for n in range(25)]
        for expected in [(25, 0), (0, 25)]:
            with CaptureQueriesContext(connection) as queries:
                result = self.profile.create_matches(url="https://batch.example/", attributes=attributes)
            self.assertEqual(result, expected)
            self.assertLess(len(queries), 15)

    def test_partial_write_rolls_back(self):
        original = Match.objects.bulk_create

        def fail_after_first(matches):
            original(matches[:1])
            raise IntegrityError("synthetic failure")

        with patch.object(Match.objects, "bulk_create", side_effect=fail_after_first):
            response = self.submit()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No changes were made.")
        self.assert_empty()

    def test_uniqueness_and_profile_isolation(self):
        self.submit(attributes=self.ids[:1])
        resource = Resource.objects.get()
        for create in (
            lambda: self.profile.resources.create(url=resource.url),
            lambda: Match.objects.create(resource=resource, attribute=self.attributes[0]),
            lambda: Match.objects.create(resource=resource, attribute=self.attributes[1], resolved_at=timezone.now()),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                create()
        with self.assertRaises(ValidationError):
            Match(resource=resource, attribute=self.foreign_attribute).full_clean()
        self.client.force_login(self.other)
        response = self.submit(attributes=[self.foreign_attribute.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Resource.objects.filter(url=resource.url).count(), 2)
        self.assertEqual(Match.objects.count(), 2)

    def test_referenced_attribute_cannot_change_identity_but_can_change_label(self):
        self.submit(attributes=self.ids[:1])
        attribute = self.attributes[0]
        edit = reverse("oblivio:attribute-edit", args=[attribute.pk])
        response = self.client.post(edit, {"kind": "email", "value": "new@example.invalid", "active": True})
        self.assertTrue(response.context["form"].errors)
        attribute.refresh_from_db()
        self.assertEqual(attribute.value, "personal@example.invalid")
        response = self.client.post(edit, {"kind": "email", "value": attribute.value, "label": "New label", "active": True})
        self.assertRedirects(response, reverse("oblivio:profile"))
        attribute.refresh_from_db()
        self.assertEqual(attribute.label, "New label")
