from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from oblivio.correspondence import eligible_matches, render_draft
from oblivio.models import Case, Event, Match, Profile, User


class CorrespondenceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="owner")
        self.profile = Profile.objects.create(owner=self.user, display_name="Owner")
        self.client.force_login(self.user)
        self.resource = self.profile.resources.create(url="https://test.example/")
        self.positive = self.make_match("sensitive-value-1", Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.negative = self.make_match("sensitive-value-2", Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.discovered = self.make_match("sensitive-value-3", Match.ValidationStatus.DISCOVERED)
        self.case = Case.objects.create(profile=self.profile, title="Erasure")
        self.case.matches.add(self.positive, self.negative, self.discovered)
        self.url = f"/cases/{self.case.pk}/correspondence/"

    def make_match(self, value, status, *, profile=None, resource=None):
        profile = profile or self.profile
        resource = resource or self.resource
        attribute = profile.attributes.create(kind="alias", value=value)
        return resource.matches.create(attribute=attribute, validation_status=status)

    def preview(self, **overrides):
        data = {"kind": "request", "matches": [self.positive.pk]}
        data.update(overrides)
        return self.client.post(self.url, data)

    def test_form_offers_only_eligible_matches(self):
        second_positive = self.make_match("sensitive-value-4", Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.case.matches.add(second_positive)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Mark as sent")
        form = response.context["form"]
        self.assertEqual(form.fields["language"].initial, "en")
        self.assertEqual(
            [choice[0] for choice in form.fields["language"].choices],
            ["en", "fr", "de", "es", "it"],
        )
        self.assertEqual(list(form.fields["matches"].queryset), [self.positive, second_positive])
        self.assertEqual(list(eligible_matches(self.case)), [self.positive, second_positive])
        self.assertEqual(form.initial["matches"], [self.positive.pk, second_positive.pk])
        self.assertContains(response, "https://test.example/")
        self.assertContains(response, "Alias")
        self.assertContains(response, "checked", count=2)
        for value in ("sensitive-value-1", "sensitive-value-2", "sensitive-value-3", "sensitive-value-4"):
            self.assertNotContains(response, value)

    def test_request_preview(self):
        response = self.preview()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["subject"], "Data erasure request - Owner")
        body = response.context["body"]
        self.assertNotIn('case "Erasure"', body)
        self.assertIn("- Alias: https://test.example/", body)
        self.assertIn("Pursuant to Article 17 of the General Data Protection Regulation (GDPR)", body)
        self.assertIn("we hereby request", body)
        self.assertNotIn("sensitive-value-1", body)
        self.assertContains(response, "Draft preview")
        self.assertContains(response, "Mark as sent")
        self.assertContains(response, 'name="event_type" value="request_sent"')
        self.assertEqual(Event.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_mark_draft_as_sent_adds_timeline_event(self):
        for kind, event_type in (("request", Event.Type.REQUEST), ("reminder", Event.Type.REMINDER)):
            with self.subTest(kind=kind):
                response = self.preview(kind=kind)
                self.assertContains(response, "Mark as sent")
                self.assertContains(response, f'name="event_type" value="{event_type.value}"')
                response = self.client.post(f"/cases/{self.case.pk}/events/", {"event_type": event_type.value})
                self.assertRedirects(response, self.case.get_absolute_url())
                event = self.case.events.get()
                self.assertEqual(event.event_type, event_type)
                self.assertEqual(event.source, Event.Source.MANUAL)
                self.assertEqual(len(mail.outbox), 0)
                self.case.events.all().delete()

    def test_language_templates_render(self):
        markers = {
            "en": "Pursuant to Article 17",
            "fr": "Conformément à",
            "de": "Gemäß Artikel 17",
            "es": "De conformidad con el artículo 17",
            "it": "Ai sensi",
        }
        for language, marker in markers.items():
            with self.subTest(language=language):
                response = self.preview(language=language)
                self.assertEqual(response.status_code, 200)
                self.assertIn(marker, response.context["body"])
                self.assertIn("https://test.example/", response.context["body"])
                reminder = self.preview(language=language, kind="reminder")
                self.assertEqual(reminder.status_code, 200)
                self.assertIn("https://test.example/", reminder.context["body"])
                self.assertNotIn('case "Erasure"', reminder.context["body"])

    def test_reminder_placeholder_and_request_date(self):
        response = self.preview(kind="reminder")
        self.assertEqual(response.context["subject"], "Reminder: data erasure request - Owner")
        self.assertIn("[date of the original request]", response.context["body"])
        response = self.preview(kind="reminder", request_date="2024-05-01")
        self.assertIn("request dated 2024-05-01", response.context["body"])
        self.assertNotIn("[date of the original request]", response.context["body"])
        self.assertEqual(Event.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_request_date_prefilled_from_timeline(self):
        occurred = timezone.now() - timezone.timedelta(days=30)
        self.case.add_action(event_type=Event.Type.REQUEST, occurred_at=occurred)
        form = self.client.get(self.url).context["form"]
        self.assertEqual(form.initial["request_date"], occurred.date())

    def test_empty_selection_rejected(self):
        response = self.preview(matches=[])
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context.get("subject"))
        self.assertContains(response, "This field is required")
        self.assertNotContains(response, 'id="draft-subject"')

    def test_ineligible_and_foreign_choices_rejected(self):
        other_user = User.objects.create(username="other")
        other_profile = Profile.objects.create(owner=other_user, display_name="Other")
        other_resource = other_profile.resources.create(url="https://foreign.example/")
        foreign = self.make_match("foreign-value", Match.ValidationStatus.CONFIRMED_POSITIVE,
                                  profile=other_profile, resource=other_resource)
        not_attached = self.make_match("sensitive-value-4", Match.ValidationStatus.CONFIRMED_POSITIVE)
        for pk in (self.negative.pk, self.discovered.pk, foreign.pk, not_attached.pk):
            response = self.preview(matches=[pk])
            self.assertIsNone(response.context.get("subject"))
            self.assertContains(response, "valid choice")
            self.assertNotContains(response, 'id="draft-subject"')
        self.assertEqual(Event.objects.count(), 0)

    def test_invalid_template_kind_rejected(self):
        response = self.preview(kind="unknown")
        self.assertIsNone(response.context.get("subject"))
        self.assertContains(response, "valid choice")

    def test_invalid_language_rejected(self):
        response = self.preview(language="xx")
        self.assertIsNone(response.context.get("subject"))
        self.assertContains(response, "valid choice")

    def test_preview_escapes_html(self):
        self.profile.display_name = "<b>Owner</b>"
        self.profile.save()
        self.case.title = "<script>alert(1)</script>"
        self.case.save()
        response = self.preview()
        self.assertNotIn(self.case.title, response.context["subject"])
        self.assertNotIn(self.case.title, response.context["body"])
        self.assertContains(response, "&lt;script&gt;")
        self.assertContains(response, "&lt;b&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_generation_changes_no_state(self):
        before = list(Match.objects.values_list("pk", "validation_status", "resolved_at"))
        response = self.preview(kind="reminder", request_date="2024-05-01")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(Match.objects.values_list("pk", "validation_status", "resolved_at")), before)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(self.case.events.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_case_without_eligible_matches(self):
        self.case.matches.remove(self.positive)
        response = self.client.get(self.url)
        self.assertContains(response, "no confirmed positive match")
        response = self.preview(matches=[self.negative.pk])
        self.assertIsNone(response.context.get("subject"))
        self.assertContains(response, "valid choice")

    def test_render_draft_enforces_eligibility(self):
        with self.assertRaises(ValidationError):
            render_draft(self.case, [], kind="request")
        with self.assertRaises(ValidationError):
            render_draft(self.case, [self.negative], kind="request")
        with self.assertRaises(ValidationError):
            render_draft(self.case, [self.positive], kind="unknown")
        with self.assertRaises(ValidationError):
            render_draft(self.case, [self.positive], kind="request", language="xx")
        other_case = Case.objects.create(profile=self.profile, title="Other")
        with self.assertRaises(ValidationError):
            render_draft(other_case, [self.positive], kind="request")
        subject, body = render_draft(self.case, [self.positive], kind="request")
        self.assertIn("Data erasure request", subject)
        self.assertIn("https://test.example/", body)

    def test_scope_and_csrf(self):
        other_user = User.objects.create(username="other")
        Profile.objects.create(owner=other_user, display_name="Other")
        self.client.force_login(other_user)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"kind": "request", "matches": []}).status_code, 404)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {"kind": "request", "matches": [self.positive.pk]}).status_code, 403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_anonymous_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_case_detail_links_to_correspondence(self):
        response = self.client.get(f"/cases/{self.case.pk}/")
        self.assertContains(response, self.url)
        self.assertContains(response, "Correspondence")
