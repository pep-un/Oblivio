from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, UpdateView

from oblivio.forms import MatchNoteForm
from oblivio.models import Match, Profile, ProfileAttribute, Resource


class MatchDetailsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username="detail-owner")
        cls.other = User.objects.create_user(username="detail-other")
        cls.profile = Profile.objects.create(owner=cls.user, display_name="Owner")
        cls.foreign = Profile.objects.create(owner=cls.other, display_name="Other")
        cls.attribute = ProfileAttribute.objects.create(
            profile=cls.profile, kind="email", value="personal@example.invalid",
            label="Work", active=False,
        )
        cls.foreign_attribute = ProfileAttribute.objects.create(
            profile=cls.foreign, kind="alias", value="foreign-private-value"
        )
        cls.resource = Resource.objects.create(
            profile=cls.profile, url="https://own.example/<script>test</script>"
        )
        cls.foreign_resource = Resource.objects.create(profile=cls.foreign, url="https://foreign.example/")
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
        cls.cross_attribute_match = Match.objects.create(resource=cls.resource, attribute=cls.foreign_attribute)

    def setUp(self):
        self.client.force_login(self.user)
        self.detail_url = reverse("oblivio:match-detail", args=[self.match.pk])
        self.edit_url = reverse("oblivio:match-edit", args=[self.match.pk])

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
            <a class="btn btn-outline-secondary" href="{self.edit_url}" aria-label="Edit match" title="Edit">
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

    def test_edit_page_uses_shared_form_and_displays_readonly_identity(self):
        response = self.client.get(self.edit_url)
        self.assertIsInstance(response.context["view"], UpdateView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "widgets/form.html")
        form = response.context["form"]
        self.assertIsInstance(form, MatchNoteForm)
        self.assertEqual(list(form.fields), ["resource_url", "personal_data", "notes"])
        self.assertTrue(form.fields["resource_url"].disabled)
        self.assertTrue(form.fields["personal_data"].disabled)
        self.assertFalse(form.fields["notes"].disabled)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, "https://own.example/&lt;script&gt;test&lt;/script&gt;")
        self.assertContains(response, "Email: personal@example.invalid (Work)")
        self.assertContains(response, f'href="{self.detail_url}">Cancel</a>')
        self.assertEqual(Match.objects.get(pk=self.match.pk).notes, self.match.notes)

    def test_edit_notes_does_not_change_forged_fields_or_validation(self):
        original_validation = self.match.validation_at
        original_resolution = self.match.resolved_at
        response = self.client.post(self.edit_url, {
            "notes": "Updated note",
            "resource_url": "https://foreign.example/",
            "personal_data": "Forged data",
            "resource": self.foreign_resource.pk,
            "attribute": self.foreign_attribute.pk,
            "owner": self.other.pk,
            "profile": self.foreign.pk,
            "validation_status": Match.ValidationStatus.CONFIRMED_NEGATIVE,
            "validation_at": "",
            "resolved_at": "",
        })
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        updated_page = self.client.get(self.detail_url)
        self.assertContains(updated_page, "Match notes saved.")
        self.assertContains(updated_page, "Updated note")
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "Updated note")
        self.assertEqual(self.match.resource_id, self.resource.pk)
        self.assertEqual(self.match.attribute_id, self.attribute.pk)
        self.assertEqual(self.match.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.assertEqual(self.match.validation_at, original_validation)
        self.assertEqual(self.match.resolved_at, original_resolution)
        self.foreign_match.refresh_from_db()
        self.assertEqual(self.foreign_match.notes, "Foreign note")

    def test_notes_can_be_cleared(self):
        self.assertRedirects(self.client.post(self.edit_url, {"notes": ""}), self.detail_url)
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "")

    def test_note_form_does_not_overwrite_unrelated_concurrent_update(self):
        form = MatchNoteForm({"notes": "Concurrent note"}, instance=Match.objects.get(pk=self.match.pk))
        self.assertTrue(form.is_valid())
        Match.objects.filter(pk=self.match.pk).update(
            validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE,
            validation_at=timezone.now(), resolved_at=None,
        )
        form.save()
        self.match.refresh_from_db()
        self.assertEqual(self.match.notes, "Concurrent note")
        self.assertEqual(self.match.validation_status, Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertIsNone(self.match.resolved_at)

    def test_foreign_unknown_and_inconsistent_matches_are_not_accessible(self):
        for pk in (self.foreign_match.pk, self.cross_resource_match.pk,
                   self.cross_attribute_match.pk, 999999):
            for name in ("oblivio:match-detail", "oblivio:match-edit"):
                with self.subTest(pk=pk, name=name):
                    url = reverse(name, args=[pk])
                    self.assertEqual(self.client.get(url).status_code, 404)
                    if name == "oblivio:match-edit":
                        self.assertEqual(self.client.post(url, {"notes": "Tampered"}).status_code, 404)
        self.foreign_match.refresh_from_db()
        self.assertEqual(self.foreign_match.notes, "Foreign note")

    def test_anonymous_and_csrf_protected(self):
        client = Client(enforce_csrf_checks=True)
        for url in (self.detail_url, self.edit_url):
            self.assertRedirects(client.get(url), reverse("login") + "?next=" + url)
        client.force_login(self.user)
        self.assertEqual(client.post(self.edit_url, {"notes": "No token"}).status_code, 403)
        client.get(self.edit_url)
        token = client.cookies["csrftoken"].value
        response = client.post(self.edit_url, {"notes": "CSRF passed", "csrfmiddlewaretoken": token})
        self.assertRedirects(response, self.detail_url)

    def test_missing_or_ambiguous_profile_fails_closed(self):
        self.client.force_login(get_user_model().objects.create_user(username="detail-no-profile"))
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.client.post(self.edit_url, {"notes": "Tampered"}).status_code, 404)
        self.client.force_login(self.user)
        Profile.objects.create(owner=self.user, display_name="Second")
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        self.assertEqual(self.client.post(self.edit_url, {"notes": "Tampered"}).status_code, 404)
