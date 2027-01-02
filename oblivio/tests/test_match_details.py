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
        # Database writes outside model validation can create inconsistent
        # records. Both directions must be excluded from all business views.
        cls.cross_resource_match = Match.objects.create(resource=cls.foreign_resource, attribute=cls.attribute)
        cls.cross_attribute_resource = cls.profile.resources.create(url="https://inconsistent.example/")
        cls.cross_attribute_match = Match.objects.create(
            resource=cls.cross_attribute_resource, attribute=cls.foreign_attribute
        )

    def setUp(self):
        super().setUp()
        self.detail_url = route("match-detail", self.match.pk)
        self.edit_url = route("resource-edit", self.resource.pk)

    def test_list_renders_accessible_grouped_actions_without_personal_values(self):
        response = self.client.get(route("match-list"))
        self.assertTemplateUsed(response, "widgets/table.html")
        self.assertContains(response, 'class="btn-group btn-group-sm"', count=1)
        self.assertContains(response, f'''
            <a class="btn btn-outline-secondary" href="{self.detail_url}" aria-label="View match details" title="Details">
              <span class="bi bi-eye" aria-hidden="true"></span>
            </a>
        ''', html=True)
        self.assertContains(response, f'''
            <a class="btn btn-outline-secondary" href="{self.edit_url}" aria-label="Edit matches at this URL" title="Edit">
              <span class="bi bi-pencil" aria-hidden="true"></span>
            </a>
        ''', html=True)
        self.assertHides(response, "personal@example.invalid", "Original note",
            route("match-detail", self.foreign_match.pk))

    def test_detail_renders_scoped_fields_and_escapes_values(self):
        response = self.client.get(self.detail_url)
        self.assertIsInstance(response.context["view"], DetailView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/match_detail.html")
        self.assertShows(response, "https://own.example/&lt;script&gt;test&lt;/script&gt;", "Email",
                         "personal@example.invalid", "Work", "Confirmed positive", "Removed",
                         "&lt;b&gt;Original note&lt;/b&gt;", "Next line", self.edit_url, route("match-list"))
        self.assertHides(response, "<script>test</script>", "<b>Original note</b>", "Foreign note",
            self.foreign_attribute.value)
        self.assertEqual(self.client.post(self.detail_url, {"notes": "Changed"}).status_code, 405)
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "<b>Original note</b>\nNext line")

    def test_resource_and_match_routes_share_rows_and_scope_the_selection(self):
        sibling = Match.objects.create(
            resource=self.resource, attribute=self.profile.attributes.create(kind="alias", value="Sibling"))
        resource_url = route("resource-detail", self.resource.pk)
        response = self.client.get(resource_url)
        self.assertShows(response, "Sibling", 'name="detail" value="resource"')
        self.assertNotContains(response, 'aria-current="location"')
        selected = self.client.get(route("match-detail", sibling.pk))
        self.assertContains(selected, 'aria-current="location"', count=1)
        self.assertContains(selected, f'id="match-{sibling.pk}" class="table-active"')
        self.assertContains(selected, "personal@example.invalid")
        for page in (response, selected):
            self.assertContains(page, 'name="revision"', count=1)
        result = self.client.post(route("match-validation", sibling.pk) + "?page=2", {
            "detail": "resource", "revision": sibling.revision, "validation_status": "confirmed_positive",
        })
        self.assertRedirects(result, resource_url + "?page=2")
        self.assertEqual(self.client.get(route("resource-detail", self.foreign_resource.pk)).status_code, 404)

    def test_previous_match_edit_url_redirects_to_shared_resource_editor(self):
        self.assertRedirects(self.client.get(route("match-edit", self.match.pk)), self.edit_url)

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
