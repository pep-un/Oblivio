from django.contrib.auth import get_user_model
from django.urls import reverse
from django.views.generic import DetailView

from oblivio.models import Match, Profile

from .helpers import InventoryTests, reviewed, route


class MatchDetailsTests(InventoryTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.attribute = cls.profile.attributes.create(
            kind="email", value="personal@example.invalid",
            label="Work", active=False,
        )
        cls.resource = cls.profile.resources.create(url="https://own.example/<script>test</script>")
        cls.match = reviewed(cls.resource, cls.attribute, removed=True, notes="<b>Original note</b>\nNext line")
        cls.cross_resource_match = Match.objects.create(resource=cls.foreign_resource, attribute=cls.attribute)
        cls.cross_attribute_resource = cls.profile.resources.create(url="https://inconsistent.example/")
        cls.cross_attribute_match = Match.objects.create(
            resource=cls.cross_attribute_resource, attribute=cls.foreign_attribute
        )

    def setUp(self):
        super().setUp()
        self.detail_url = route("match-detail", self.match.pk)
        self.edit_url = route("match-edit", self.match.pk)

    def test_inventory_uses_match_cards_without_personal_values(self):
        response = self.client.get(route("match-list"))
        self.assertTemplateUsed(response, "widgets/match_summary.html")
        self.assertContains(response, f'href="{self.detail_url}"')
        self.assertContains(response, f'href="{self.edit_url}"')
        self.assertContains(response, 'aria-label="Match actions"')
        self.assertContains(response, 'title="Details"')
        self.assertContains(response, 'title="Edit"')
        self.assertContains(response, "bi-eye")
        self.assertContains(response, "bi-pencil")
        self.assertNotContains(response, 'aria-label="Edit matches at this URL"')
        self.assertHides(response, "personal@example.invalid", "Original note", "Work",
            route("match-detail", self.foreign_match.pk))

    def test_detail_renders_scoped_fields_and_escapes_values(self):
        response = self.client.get(self.detail_url)
        self.assertIsInstance(response.context["view"], DetailView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/match_detail.html")
        self.assertShows(response, "Source", 'title="Open source"', "Email",
                         "personal@example.invalid", "Work", "Confirmed positive", "Removed",
                         "&lt;b&gt;Original note&lt;/b&gt;", "Next line", self.edit_url,
                         f"?match={self.match.pk}", route("match-list"))
        self.assertNotContains(response, ">https://own.example/", html=False)
        self.assertHides(response, "<script>test</script>", "<b>Original note</b>", "Foreign note",
            self.foreign_attribute.value, route("resource-edit", self.resource.pk))
        self.assertEqual(self.client.post(self.detail_url, {"notes": "Changed"}).status_code, 405)
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "<b>Original note</b>\nNext line")

    def test_resource_and_match_details_have_distinct_scopes(self):
        sibling = Match.objects.create(
            resource=self.resource, attribute=self.profile.attributes.create(kind="alias", value="Sibling")
        )
        resource_url = route("resource-detail", self.resource.pk)
        response = self.client.get(resource_url)
        self.assertTemplateUsed(response, "pages/resource_detail.html")
        self.assertShows(response, "Alias", 'name="detail" value="resource"', "Source", 'title="Open source"')
        self.assertNotContains(response, ">https://own.example/", html=False)
        self.assertNotContains(response, "Sibling")

        selected = self.client.get(route("match-detail", sibling.pk))
        self.assertContains(selected, "Sibling")
        self.assertContains(selected, f'name="detail" value="{sibling.pk}"')
        self.assertNotContains(selected, "personal@example.invalid")

        result = self.client.post(route("match-validation", sibling.pk) + "?page=2", {
            "detail": "resource", "revision": sibling.revision, "validation_status": "confirmed_positive",
        })
        self.assertRedirects(result, resource_url + "?page=2")
        result = self.client.post(route("match-validation", sibling.pk), {
            "detail": str(sibling.pk), "revision": sibling.revision, "validation_status": "confirmed_positive",
        })
        self.assertRedirects(result, route("match-detail", sibling.pk))
        self.assertEqual(self.client.get(route("resource-detail", self.foreign_resource.pk)).status_code, 404)

    def test_match_edit_is_dedicated_and_updates_validation_and_notes(self):
        response = self.client.get(self.edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pages/match_edit.html")
        self.assertContains(response, 'name="validation_status"')
        self.assertContains(response, 'name="notes"')
        self.assertNotContains(response, 'name="url"')

        revision = response.context["form"].initial["revision"]
        response = self.client.post(self.edit_url, {
            "revision": revision,
            "validation_status": Match.ValidationStatus.DISCOVERED,
            "notes": "Reconsidered",
        })
        self.assertRedirects(response, self.detail_url)
        self.match.refresh_from_db()
        self.assertEqual(self.match.validation_status, Match.ValidationStatus.DISCOVERED)
        self.assertIsNone(self.match.resolved_at)
        self.assertEqual(self.match.notes, "Reconsidered")

    def test_match_edit_rejects_stale_revision_without_changes(self):
        response = self.client.get(self.edit_url)
        revision = response.context["form"].initial["revision"]
        Match.objects.filter(pk=self.match.pk).update(notes="Concurrent note")
        response = self.client.post(self.edit_url, {
            "revision": revision,
            "validation_status": self.match.validation_status,
            "notes": "Stale note",
        })
        self.assertContains(response, "Reload the page")
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "Concurrent note")

    def test_foreign_unknown_and_inconsistent_matches_are_not_accessible(self):
        for pk in (self.foreign_match.pk, self.cross_resource_match.pk,
                   self.cross_attribute_match.pk, 999999):
            for name in ("oblivio:match-detail", "oblivio:match-edit"):
                with self.subTest(pk=pk, name=name):
                    url = reverse(name, args=[pk])
                    self.assertEqual(self.client.get(url).status_code, 404)
        self.foreign_match.refresh_from_db()
        self.assertEqual(self.foreign_match.notes, "Foreign note")

    def test_missing_or_ambiguous_profile_fails_closed(self):
        self.client.force_login(get_user_model().objects.create_user(username="detail-no-profile"))
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.client.force_login(self.user)
        Profile.objects.create(owner=self.user, display_name="Second")
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
