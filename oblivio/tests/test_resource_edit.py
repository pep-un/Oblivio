from unittest.mock import patch

from django.db import IntegrityError, OperationalError
from django.test import Client
from django.urls import reverse
from django.views.generic import UpdateView

from oblivio.models import Match, ProfileAttribute, Resource

from .helpers import InventoryTests, editor_payload, reviewed, route


class ResourceEditTests(InventoryTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.email = cls.profile.attributes.create(
            kind="email", value="personal@example.invalid",
            label="Work", active=False,
        )
        cls.phone = cls.profile.attributes.create(kind="phone", value="0123456789")
        cls.alias = cls.profile.attributes.create(kind="alias", value="<script>Alias</script>")
        cls.inactive = cls.profile.attributes.create(kind="other", value="Unlinked inactive", active=False)
        cls.resource = cls.profile.resources.create(url="https://own.example/")
        cls.other_resource = cls.profile.resources.create(url="https://other.example/")
        cls.email_match = reviewed(cls.resource, cls.email, removed=True, notes="Original email note")
        cls.phone_match = cls.resource.matches.create(attribute=cls.phone, notes=" Original phone note ")
        cls.other_match = cls.other_resource.matches.create(attribute=cls.phone, notes="Other URL")

    def setUp(self):
        super().setUp()
        self.url = route("resource-edit", self.resource.pk)

    def matches(self):
        return list(self.resource.matches.order_by("pk"))

    def payload(self, **changes):
        return editor_payload(self.client.get(self.url).context["form"]) | changes

    def save_editor(self, **changes):
        response = self.client.post(self.url, self.payload(**changes), follow=True)
        self.assertRedirects(response, self.url)
        return response

    def assertMatch(self, match, status, notes=None, *, removed=False):
        match.refresh_from_db()
        self.assertEqual(match.validation_status, status)
        self.assertEqual(match.validation_at is None, status == Match.ValidationStatus.DISCOVERED)
        self.assertEqual(match.resolved_at is not None, removed)
        if notes is not None:
            self.assertEqual(match.notes, notes)

    def assert_original(self):
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.url, "https://own.example/")
        self.assertEqual(self.resource.matches.count(), 2)
        self.assertMatch(self.email_match, Match.ValidationStatus.CONFIRMED_POSITIVE, "Original email note", removed=True)
        self.assertMatch(self.phone_match, Match.ValidationStatus.DISCOVERED, " Original phone note ")

    def test_page_prechecks_linked_attributes_and_renders_editable_fields(self):
        r = self.client.get(self.url)
        self.assertIsInstance(r.context["view"], UpdateView)
        self.assertTemplateUsed(r, "main.html")
        self.assertTemplateUsed(r, "pages/resource_edit.html")
        for name in ("url", "revision", "confirm_removals", "matches-0-notes", "matches-1-notes"):
            self.assertContains(r, f'name="{name}"', count=1)
        self.assertContains(r, ' checked>', count=2)
        for index, match in enumerate(self.matches()):
            self.assertContains(r, f'name="matches-{index}-id" value="{match.pk}"')
            self.assertContains(r, f'name="matches-{index}-resource" value="{self.resource.pk}"')
        form = r.context["form"]
        self.assertEqual(set(form.initial["attributes"]), {self.email.pk, self.phone.pk})
        self.assertFalse(form.fields["url"].disabled)
        self.assertEqual(
            set(form.fields["attributes"].queryset.values_list("pk", flat=True)),
            {self.email.pk, self.phone.pk, self.alias.pk},
        )
        self.assertContains(r, 'name="attributes"', count=3)
        self.assertShows(r, 'name="matches-0-validation_status"', 'name="matches-1-validation_status"',
            'name="bulk_status"', 'name="bulk_all"')
        for column in ("match-col-type", "match-col-validation", "match-col-removal"):
            self.assertContains(r, column, count=3)
        self.assertShows(r, 'name="matches-0-bulk_selected"', 'name="csrfmiddlewaretoken"',
            "&lt;script&gt;Alias&lt;/script&gt;")
        self.assertHides(r, "<script>Alias</script>", "Foreign private value", "Unlinked inactive")
        self.assert_original()
        for match in self.matches():
            response = self.client.get(route("match-edit", match.pk))
            self.assertEqual(response.status_code, 200)
            self.assertTemplateUsed(response, "pages/match_edit.html")

    def test_individual_validation_and_notes_are_independent(self):
        response = self.save_editor(**{
            "matches-0-validation_status": Match.ValidationStatus.CONFIRMED_NEGATIVE,
            "matches-0-notes": "Reconsidered",
            "matches-1-validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE,
            "matches-1-notes": "Verified phone",
        })
        self.assertContains(response, "0 added, 0 removed, 2 updated")
        self.assertMatch(self.email_match, Match.ValidationStatus.CONFIRMED_NEGATIVE, "Reconsidered")
        self.assertMatch(self.phone_match, Match.ValidationStatus.CONFIRMED_POSITIVE, "Verified phone")
        self.assertMatch(self.other_match, Match.ValidationStatus.DISCOVERED, "Other URL")

    def test_bulk_selected_override_and_bulk_all_leave_other_url_alone(self):
        self.save_editor(**{
            "bulk_status": Match.ValidationStatus.CONFIRMED_NEGATIVE,
            "matches-1-bulk_selected": "on",
            "matches-1-validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE,
        })
        self.assertMatch(self.phone_match, Match.ValidationStatus.CONFIRMED_NEGATIVE, " Original phone note ")
        self.assertMatch(self.email_match, Match.ValidationStatus.CONFIRMED_POSITIVE, removed=True)
        self.save_editor(bulk_status=Match.ValidationStatus.DISCOVERED, bulk_all="on")
        for match in self.matches():
            self.assertMatch(match, Match.ValidationStatus.DISCOVERED)
        self.assertMatch(self.other_match, Match.ValidationStatus.DISCOVERED, "Other URL")

    def test_removal_requires_confirmation_and_addition_starts_discovered(self):
        attrs = [self.phone.pk, self.alias.pk]
        response = self.client.post(self.url, self.payload(attributes=attrs))
        self.assertContains(response, "Confirm the permanent deletion")
        self.assert_original()
        self.save_editor(attributes=attrs, confirm_removals="on", **{"matches-1-notes": "Retained note"})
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
        self.save_editor(
            url="HTTPS://NEW.EXAMPLE:443#fragment",
            **{"matches-1-validation_status": Match.ValidationStatus.CONFIRMED_NEGATIVE},
        )
        self.resource.refresh_from_db()
        self.assertEqual(self.resource.url, "https://new.example/")
        self.assertMatch(self.email_match, Match.ValidationStatus.DISCOVERED, "Original email note")
        self.assertMatch(self.phone_match, Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertEqual(self.phone_match.resource_id, self.resource.pk)
        self.other_resource.refresh_from_db()
        self.assertEqual(self.other_resource.url, "https://other.example/")

    def test_explicit_bulk_validation_of_new_url_does_not_keep_old_resolution(self):
        self.save_editor(
            url="https://new.example/",
            bulk_status=Match.ValidationStatus.CONFIRMED_POSITIVE, bulk_all="on",
        )
        for match in self.matches():
            self.assertMatch(match, Match.ValidationStatus.CONFIRMED_POSITIVE)

    def test_invalid_urls_selection_and_tampered_rows_are_atomic(self):
        data = self.payload()
        for overrides in (
            {"url": "file:///tmp/foo"}, {"url": self.other_resource.url}, {"attributes": []},
            {"attributes": [self.email.pk, self.foreign_attribute.pk]},
            {"attributes": [self.email.pk, self.inactive.pk]},
            {"matches-0-id": self.foreign_match.pk}, {"matches-0-id": self.phone_match.pk},
            {"matches-0-validation_status": "removed"}, {"matches-TOTAL_FORMS": 100000},
            {"matches-TOTAL_FORMS": 1}, {"matches-INITIAL_FORMS": 0},
            {"matches-0-resource": self.foreign_resource.pk},
            {"matches-0-id": self.phone_match.pk, "matches-1-id": self.email_match.pk},
            {"bulk_status": Match.ValidationStatus.CONFIRMED_POSITIVE},
            {"matches-0-bulk_selected": "on"}, {"revision": "é" * 64},
        ):
            with self.subTest(overrides=overrides):
                response = self.client.post(self.url, data | overrides)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assert_original()

    def test_empty_resource_accepts_first_association(self):
        self.resource.matches.all().delete()
        self.save_editor(attributes=[self.alias.pk])
        self.assertEqual(self.resource.matches.get().attribute, self.alias)

    def test_stale_edit_cannot_overwrite_concurrent_updates_or_delete_new_matches(self):
        data = self.payload(attributes=[self.email.pk, self.phone.pk, self.alias.pk])
        self.alias.value = "Different alias"
        self.alias.save()
        self.assertContains(self.client.post(self.url, data), "Reload the page before saving")
        self.assert_original()
        data = self.payload(**{"matches-0-notes": "Stale edit"})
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
        with patch.object(Resource, "update_matches", side_effect=OperationalError("database is locked")):
            self.assertContains(self.client.post(self.url, self.payload()), "The database is busy")
        with patch.object(Resource, "update_matches", side_effect=OperationalError("unexpected")):
            with self.assertRaises(OperationalError):
                self.client.post(self.url, self.payload())
        self.assert_original()

    def test_partial_failure_rolls_back_url_notes_and_deletion(self):
        data = self.payload(
            url="https://new.example/", attributes=[self.phone.pk, self.alias.pk],
            confirm_removals="on", **{"matches-1-notes": "Changed"},
        )
        with patch.object(Match.objects, "bulk_create", side_effect=IntegrityError("synthetic")):
            response = self.client.post(self.url, data)
        self.assertContains(response, "No changes were made.")
        self.assert_original()

    def test_access_csrf_and_inconsistent_resource_are_rejected(self):
        foreign_url = route("resource-edit", self.foreign_resource.pk)
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.assertEqual(self.client.post(foreign_url, self.payload()).status_code, 404)
        client = Client(enforce_csrf_checks=True)
        self.assertRedirects(client.get(self.url), reverse("login") + "?next=" + self.url)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, self.payload()).status_code, 403)
        client.get(self.url)
        token = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(self.url, self.payload(csrfmiddlewaretoken=token)), self.url)
        data = self.payload()
        Match.objects.create(resource=self.resource, attribute=self.foreign_attribute)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, data).status_code, 404)

    def test_large_editor_preserves_other_pages_and_rejects_replayed_page(self):
        attrs = [self.profile.attributes.create(kind="alias", value=f"Batch {i:03}") for i in range(208)]
        self.profile.create_matches(url=self.resource.url, attributes=attrs)
        create = self.client.get(route("match-create"), {"page": 2})
        self.assertContains(create, 'type="checkbox"', count=100)
        self.assertShows(create, "Submit one page at a time", "Save and continue")
        batch = {"url": self.resource.url, "attributes": [attrs[0].pk], "continue": "1"}
        result = self.client.post(route("match-create"), batch, follow=True)
        self.assertEqual(result.context["form"]["url"].value(), self.resource.url)
        self.assertEqual(result.context["form"].page.number, 2)
        page = self.url + "?page=2"
        form = self.client.get(page).context["form"]
        data = editor_payload(form)
        self.assertEqual(form.page.paginator.num_pages, 3)
        self.assertEqual(len(form.rows), 100)
        data["matches-0-notes"] = "Second page"
        self.assertEqual(self.client.post(self.url, data).status_code, 200)
        self.assertRedirects(self.client.post(page, data), page)
        self.assertEqual(self.resource.matches.count(), 210)
        self.assertEqual(self.resource.matches.get(notes="Second page").pk, form.rows[0].instance.pk)
        self.email_match.refresh_from_db()
        self.assertEqual(self.email_match.notes, "Original email note")
        self.assertEqual(self.client.post(page, data).status_code, 200)
        # An explicit global decision includes retained matches on the other pages.
        data = editor_payload(self.client.get(page).context["form"])
        data.update(bulk_all="on", bulk_status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertRedirects(self.client.post(page, data), page)
        self.assertEqual(self.resource.matches.filter(
            validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE,
            resolved_at__isnull=True,
        ).count(), 210)
        # Clearing this page cannot delete rows elsewhere.
        data = editor_payload(self.client.get(page).context["form"])
        data.update(attributes=[], confirm_removals="on")
        self.assertRedirects(self.client.post(page, data), page)
        self.assertEqual(self.resource.matches.count(), 110)
        self.assertTrue(self.resource.matches.filter(pk=self.email_match.pk).exists())
