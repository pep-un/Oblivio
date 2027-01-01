from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView

from oblivio.models import Match, Profile

from .helpers import create_owner


class MatchDetailsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user, cls.profile = create_owner("detail-owner", "Owner")
        cls.other, cls.foreign = create_owner("detail-other", "Other")
        cls.attribute = cls.profile.attributes.create(
            kind="email", value="personal@example.invalid",
            label="Work", active=False,
        )
        cls.foreign_attribute = cls.foreign.attributes.create(kind="alias", value="foreign-private-value")
        cls.resource = cls.profile.resources.create(url="https://own.example/<script>test</script>")
        cls.foreign_resource = cls.foreign.resources.create(url="https://foreign.example/")
        now = timezone.now()
        cls.match = Match.objects.create(
            resource=cls.resource, attribute=cls.attribute, notes="<b>Original note</b>\nNext line",
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=now, resolved_at=now,
        )
        cls.foreign_match = Match.objects.create(
            resource=cls.foreign_resource, attribute=cls.foreign_attribute, notes="Foreign note"
        )
        # Database writes outside the normal service can create inconsistent
        # records. Both directions must be excluded from all business views.
        cls.cross_resource_match = Match.objects.create(resource=cls.foreign_resource, attribute=cls.attribute)
        cls.cross_attribute_resource = cls.profile.resources.create(url="https://inconsistent.example/")
        cls.cross_attribute_match = Match.objects.create(
            resource=cls.cross_attribute_resource, attribute=cls.foreign_attribute
        )

    def setUp(self):
        self.client.force_login(self.user)
        self.detail_url = reverse("oblivio:match-detail", args=[self.match.pk])
        self.edit_url = reverse("oblivio:resource-edit", args=[self.resource.pk])

    def test_list_renders_accessible_grouped_actions_without_personal_values(self):
        response = self.client.get(reverse("oblivio:match-list"))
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
        self.assertNotContains(response, "personal@example.invalid")
        self.assertNotContains(response, "Original note")
        self.assertNotContains(response, reverse("oblivio:match-detail", args=[self.foreign_match.pk]))

    def test_detail_renders_scoped_fields_and_escapes_values(self):
        response = self.client.get(self.detail_url)
        self.assertIsInstance(response.context["view"], DetailView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/match_detail.html")
        for value in ("https://own.example/&lt;script&gt;test&lt;/script&gt;", "Email",
                      "personal@example.invalid", "Work", "Confirmed positive", "Removed",
                      "&lt;b&gt;Original note&lt;/b&gt;", "Next line", self.edit_url,
                      reverse("oblivio:match-list")):
            self.assertContains(response, value)
        self.assertNotContains(response, "<script>test</script>")
        self.assertNotContains(response, "<b>Original note</b>")
        self.assertNotContains(response, "Foreign note")
        self.assertNotContains(response, "foreign-private-value")
        self.assertEqual(self.client.post(self.detail_url, {"notes": "Changed"}).status_code, 405)
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "<b>Original note</b>\nNext line")

    def test_resource_and_match_routes_share_rows_and_scope_the_selection(self):
        sibling = Match.objects.create(
            resource=self.resource, attribute=self.profile.attributes.create(kind="alias", value="Sibling"))
        resource_url = reverse("oblivio:resource-detail", args=[self.resource.pk])
        response = self.client.get(resource_url)
        self.assertContains(response, "Sibling")
        self.assertNotContains(response, 'aria-current="location"')
        selected = self.client.get(reverse("oblivio:match-detail", args=[sibling.pk]))
        self.assertContains(selected, 'aria-current="location"', count=1)
        self.assertContains(selected, f'id="match-{sibling.pk}" class="table-active"')
        self.assertContains(selected, "personal@example.invalid")
        for page in (response, selected):
            self.assertContains(page, 'name="revision"', count=1)
        foreign = reverse("oblivio:resource-detail", args=[self.foreign_resource.pk])
        self.assertEqual(self.client.get(foreign).status_code, 404)

    def test_previous_match_edit_url_redirects_to_shared_resource_editor(self):
        self.assertRedirects(
            self.client.get(reverse("oblivio:match-edit", args=[self.match.pk])),
            self.edit_url,
        )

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
