from unittest.mock import patch

from django.db import IntegrityError, OperationalError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.views.generic import UpdateView

from oblivio.models import Match, ProfileAttribute
from oblivio.services import resource_revision

from .helpers import create_owner


class ResourceEditTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user, cls.profile = create_owner("edit-owner", "Owner")
        cls.other, cls.foreign = create_owner("edit-foreign", "Other")
        cls.email = cls.profile.attributes.create(
            kind="email", value="personal@example.invalid",
            label="Work", active=False,
        )
        cls.phone = cls.profile.attributes.create(kind="phone", value="0123456789")
        cls.alias = cls.profile.attributes.create(kind="alias", value="<script>Alias</script>")
        cls.inactive = cls.profile.attributes.create(kind="other", value="Unlinked inactive", active=False)
        cls.foreign_attribute = cls.foreign.attributes.create(kind="alias", value="Foreign private value")
        cls.resource = cls.profile.resources.create(url="https://own.example/")
        cls.other_resource = cls.profile.resources.create(url="https://other.example/")
        cls.foreign_resource = cls.foreign.resources.create(url="https://foreign.example/")
        now = timezone.now()
        cls.email_match = Match.objects.create(
            resource=cls.resource, attribute=cls.email,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=now, resolved_at=now, notes="Original email note",
        )
        cls.phone_match = Match.objects.create(
            resource=cls.resource, attribute=cls.phone,
            validation_status=Match.ValidationStatus.DISCOVERED, notes=" Original phone note ",
        )
        cls.other_match = Match.objects.create(resource=cls.other_resource, attribute=cls.phone, notes="Other URL")
        cls.foreign_match = Match.objects.create(
            resource=cls.foreign_resource, attribute=cls.foreign_attribute, notes="Foreign note"
        )

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("oblivio:resource-edit", args=[self.resource.pk])

    def matches(self):
        return list(self.resource.matches.order_by("pk"))

    def payload(self, *, attributes=None, url=None, overrides=None, **extra):
        self.resource.refresh_from_db()
        matches = self.matches()
        result = {
            "url": self.resource.url if url is None else url,
            "attributes": [m.attribute_id for m in matches] if attributes is None else attributes,
            "revision": resource_revision(self.resource, matches),
            "matches-TOTAL_FORMS": len(matches),
            "matches-INITIAL_FORMS": len(matches),
            "matches-MIN_NUM_FORMS": 0,
            "matches-MAX_NUM_FORMS": len(matches),
            "bulk-status": "",
        }
        for i, match in enumerate(matches):
            result.update({
                f"matches-{i}-match_id": match.pk,
                f"matches-{i}-validation_status": match.validation_status,
                f"matches-{i}-notes": match.notes,
            })
        result.update(overrides or {})
        result.update(extra)
        return result

    def assert_original(self):
        self.resource.refresh_from_db()
        self.email_match.refresh_from_db()
        self.phone_match.refresh_from_db()
        self.assertEqual(self.resource.url, "https://own.example/")
        self.assertEqual(self.resource.matches.count(), 2)
        self.assertEqual(self.email_match.notes, "Original email note")
        self.assertEqual(self.email_match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.assertIsNotNone(self.email_match.resolved_at)
        self.assertEqual(self.phone_match.notes, " Original phone note ")
        self.assertEqual(self.phone_match.validation_status, Match.ValidationStatus.DISCOVERED)

    def test_page_prechecks_linked_attributes_and_renders_editable_fields(self):
        r = self.client.get(self.url)
        self.assertIsInstance(r.context["view"], UpdateView)
        self.assertTemplateUsed(r, "main.html")
        self.assertTemplateUsed(r, "pages/resource_edit.html")
        for name in ("url", "revision", "confirm_removals", "matches-0-notes", "matches-1-notes"):
            self.assertContains(r, f'name="{name}"', count=1)
        self.assertContains(r, ' checked>', count=2)
        form = r.context["form"]
        self.assertEqual(set(form.initial["attributes"]), {self.email.pk, self.phone.pk})
        self.assertFalse(form.fields["url"].disabled)
        self.assertEqual(
            set(form.fields["attributes"].queryset.values_list("pk", flat=True)),
            {self.email.pk, self.phone.pk, self.alias.pk},
        )
        self.assertContains(r, 'name="attributes"', count=3)
        self.assertContains(r, 'name="matches-0-validation_status"')
        self.assertContains(r, 'name="matches-1-validation_status"')
        self.assertContains(r, 'name="bulk-status"')
        self.assertContains(r, 'name="bulk-all_matches"')
        for column in ("match-col-type", "match-col-validation", "match-col-removal"):
            self.assertContains(r, column, count=3)
        self.assertContains(r, 'name="matches-0-bulk_selected"')
        self.assertContains(r, 'name="csrfmiddlewaretoken"')
        self.assertContains(r, "&lt;script&gt;Alias&lt;/script&gt;")
        self.assertNotContains(r, "<script>Alias</script>")
        self.assertNotContains(r, "Foreign private value")
        self.assertNotContains(r, "Unlinked inactive")
        self.assert_original()
        for match in self.matches():
            self.assertRedirects(
                self.client.get(reverse("oblivio:match-edit", args=[match.pk])), self.url
            )

    def test_individual_validation_and_notes_are_independent(self):
        response = self.client.post(self.url, self.payload(overrides={
            "matches-0-validation_status": Match.ValidationStatus.CONFIRMED_NEGATIVE,
            "matches-0-notes": "Reconsidered",
            "matches-1-validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE,
            "matches-1-notes": "Verified phone",
        }))
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        self.assertContains(self.client.get(self.url), "0 added, 0 removed, 2 updated")
        self.email_match.refresh_from_db()
        self.phone_match.refresh_from_db()
        self.assertEqual(self.email_match.validation_status, Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertIsNone(self.email_match.resolved_at)
        self.assertIsNotNone(self.email_match.validation_at)
        self.assertEqual(self.email_match.notes, "Reconsidered")
        self.assertEqual(self.phone_match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.assertEqual(self.phone_match.notes, "Verified phone")
        self.assertIsNotNone(self.phone_match.validation_at)
        self.other_match.refresh_from_db()
        self.assertEqual(self.other_match.notes, "Other URL")

    def test_bulk_selected_override_and_bulk_all_leave_other_url_alone(self):
        response = self.client.post(self.url, self.payload(overrides={
            "bulk-status": Match.ValidationStatus.CONFIRMED_NEGATIVE,
            "matches-1-bulk_selected": "on",
            "matches-1-validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE,
        }))
        self.assertRedirects(response, self.url)
        self.phone_match.refresh_from_db()
        self.email_match.refresh_from_db()
        self.assertEqual(self.phone_match.validation_status, Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertEqual(self.phone_match.notes, " Original phone note ")
        self.assertEqual(self.email_match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.assertIsNotNone(self.email_match.resolved_at)

        response = self.client.post(self.url, self.payload(overrides={
            "bulk-status": Match.ValidationStatus.DISCOVERED,
            "bulk-all_matches": "on",
        }))
        self.assertRedirects(response, self.url)
        for match in self.matches():
            self.assertEqual(match.validation_status, Match.ValidationStatus.DISCOVERED)
            self.assertIsNone(match.validation_at)
            self.assertIsNone(match.resolved_at)
        self.other_match.refresh_from_db()
        self.assertEqual(self.other_match.validation_status, Match.ValidationStatus.DISCOVERED)
        self.assertEqual(self.other_match.notes, "Other URL")

    def test_removal_requires_confirmation_and_addition_starts_discovered(self):
        attrs = [self.phone.pk, self.alias.pk]
        response = self.client.post(self.url, self.payload(attributes=attrs))
        self.assertContains(response, "Confirm the permanent deletion")
        self.assert_original()
        response = self.client.post(self.url, self.payload(
            attributes=attrs, confirm_removals="on",
            overrides={"matches-1-notes": "Retained note"},
        ))
        self.assertRedirects(response, self.url)
        self.assertFalse(Match.objects.filter(pk=self.email_match.pk).exists())
        self.phone_match.refresh_from_db()
        self.assertEqual(self.phone_match.notes, "Retained note")
        new_match = Match.objects.get(resource=self.resource, attribute=self.alias)
        self.assertEqual(new_match.validation_status, Match.ValidationStatus.DISCOVERED)
        self.assertEqual(new_match.notes, "")
        self.assertEqual(self.resource.matches.count(), 2)
        self.assertTrue(ProfileAttribute.objects.filter(pk=self.email.pk).exists())
        self.assertTrue(Match.objects.filter(pk=self.other_match.pk).exists())

    def test_url_change_updates_shared_resource_and_resets_stale_validation(self):
        response = self.client.post(self.url, self.payload(
            url="HTTPS://NEW.EXAMPLE:443#fragment",
            overrides={"matches-1-validation_status": Match.ValidationStatus.CONFIRMED_NEGATIVE},
        ))
        self.assertRedirects(response, self.url)
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.url, "https://new.example/")
        self.email_match.refresh_from_db()
        self.phone_match.refresh_from_db()
        self.assertEqual(self.email_match.validation_status, Match.ValidationStatus.DISCOVERED)
        self.assertIsNone(self.email_match.validation_at)
        self.assertIsNone(self.email_match.resolved_at)
        self.assertEqual(self.email_match.notes, "Original email note")
        self.assertEqual(self.phone_match.validation_status, Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertIsNotNone(self.phone_match.validation_at)
        self.assertEqual(self.phone_match.resource_id, self.resource.pk)
        self.other_resource.refresh_from_db()
        self.assertEqual(self.other_resource.url, "https://other.example/")

    def test_explicit_bulk_validation_of_new_url_does_not_keep_old_resolution(self):
        response = self.client.post(self.url, self.payload(
            url="https://new.example/",
            overrides={"bulk-status": Match.ValidationStatus.CONFIRMED_POSITIVE, "bulk-all_matches": "on"},
        ))
        self.assertRedirects(response, self.url)
        for match in self.matches():
            self.assertEqual(match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
            self.assertIsNotNone(match.validation_at)
            self.assertIsNone(match.resolved_at)

    def test_invalid_urls_selection_and_tampered_rows_are_atomic(self):
        invalid_payloads = [
            self.payload(url="file:///tmp/foo"),
            self.payload(url=self.other_resource.url),
            self.payload(attributes=[]),
            self.payload(attributes=[self.email.pk, self.foreign_attribute.pk]),
            self.payload(attributes=[self.email.pk, self.inactive.pk]),
            self.payload(overrides={"matches-0-match_id": self.foreign_match.pk}),
            self.payload(overrides={"matches-0-match_id": self.phone_match.pk}),
            self.payload(overrides={"matches-0-validation_status": "removed"}),
            self.payload(overrides={"matches-TOTAL_FORMS": 100000}),
            self.payload(overrides={"matches-TOTAL_FORMS": 1}),
            self.payload(overrides={"bulk-status": Match.ValidationStatus.CONFIRMED_POSITIVE}),
            self.payload(overrides={"matches-0-bulk_selected": "on"}),
            self.payload(overrides={"revision": "é" * 64}),
        ]
        for data in invalid_payloads:
            with self.subTest(data=data):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 200)
                self.assert_original()

    def test_stale_edit_cannot_overwrite_concurrent_updates_or_delete_new_matches(self):
        data = self.payload(overrides={"matches-0-notes": "Stale edit"})
        Match.objects.filter(pk=self.email_match.pk).update(notes="Concurrent update")
        response = self.client.post(self.url, data)
        self.assertContains(response, "Reload the page before saving")
        self.email_match.refresh_from_db()
        self.assertEqual(self.email_match.notes, "Concurrent update")
        data = self.payload()
        Match.objects.create(resource=self.resource, attribute=self.alias)
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.resource.matches.count(), 3)

    def test_database_lock_is_retryable_but_other_database_errors_propagate(self):
        with patch("oblivio.views.update_resource_matches", side_effect=OperationalError("database is locked")):
            self.assertContains(self.client.post(self.url, self.payload()), "The database is busy")
        with patch("oblivio.views.update_resource_matches", side_effect=OperationalError("unexpected")):
            with self.assertRaises(OperationalError):
                self.client.post(self.url, self.payload())
        self.assert_original()

    def test_partial_failure_rolls_back_url_notes_and_deletion(self):
        data = self.payload(
            url="https://new.example/", attributes=[self.phone.pk, self.alias.pk],
            confirm_removals="on", overrides={"matches-1-notes": "Changed"},
        )
        with patch.object(Match.objects, "create", side_effect=IntegrityError("synthetic")):
            response = self.client.post(self.url, data)
        self.assertContains(response, "No changes were made.")
        self.assert_original()

    def test_access_csrf_and_inconsistent_resource_are_rejected(self):
        foreign_url = reverse("oblivio:resource-edit", args=[self.foreign_resource.pk])
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, self.payload()).status_code, 404)
        client = Client(enforce_csrf_checks=True)
        self.assertRedirects(client.get(self.url), reverse("login") + "?next=" + self.url)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.payload()).status_code, 403)
        client.get(self.url)
        token = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(self.url, self.payload(csrfmiddlewaretoken=token)), self.url)
        Match.objects.create(resource=self.resource, attribute=self.foreign_attribute)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.payload()).status_code, 404)
