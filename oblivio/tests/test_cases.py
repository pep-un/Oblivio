from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.utils import timezone

from oblivio.case_services import add_action, change_resolution, save_case
from oblivio.models import Case, Event, Match, Profile, User
from oblivio.services import confirm_discovered_match, resource_revision, update_match_resolution


class CaseTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="owner")
        self.profile = Profile.objects.create(owner=self.user, display_name="Owner")
        self.client.force_login(self.user)
        self.resource = self.profile.resources.create(url="https://test.example/")
        self.match = self.make_match("alias", Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.case = self.save([self.match])
        self.url = f"/cases/{self.case.pk}/"

    def make_match(self, value, status=Match.ValidationStatus.DISCOVERED):
        attr = self.profile.attributes.create(kind="alias", value=value)
        return self.resource.matches.create(
            attribute=attr, validation_status=status,
            resolved_at=timezone.now() if status == Match.ValidationStatus.CONFIRMED_POSITIVE else None,
        )

    def save(self, matches, case=None):
        return save_case(
            profile=self.profile, case_id=case.pk if case else None, matches=matches,
            title="Erasure", description="", revision=case.updated_at.isoformat() if case else "",
        )

    def resolve(self):
        change_resolution(profile=self.profile, case_id=self.case.pk, action="resolve")
        self.case.refresh_from_db()

    def test_create_edit_and_delete(self):
        response = self.client.post("/cases/new/", {"title": "Empty"})
        empty = Case.objects.get(title="Empty")
        self.assertRedirects(response, f"/cases/{empty.pk}/")
        self.assertFalse(empty.can_resolve())
        self.assertContains(self.client.get("/cases/"), "Empty")
        self.assertContains(self.client.get(self.url + "edit/"), "checked")
        other = self.make_match("other")
        form = dict(title="Group", matches=[self.match.pk, other.pk],
                    revision=self.case.updated_at.isoformat())
        self.assertRedirects(self.client.post(self.url + "edit/", form), self.url)
        self.assertEqual(self.case.matches.count(), 2)
        self.assertContains(self.client.post(self.url + "edit/", form), "Reload")
        self.assertContains(self.client.get(self.url + "delete/"), "detached")
        self.assertRedirects(self.client.post(self.url + "delete/"), "/cases/")
        self.assertFalse(Event.objects.filter(case=self.case).exists())
        self.assertEqual(Match.objects.filter(case=None).count(), 2)

    def test_eligibility_and_detach(self):
        negative = self.make_match("negative", Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.case = self.save([negative], self.case)
        self.assertEqual(self.client.post(self.url + "resolution/", {"action": "resolve"}).status_code, 400)
        self.case = self.save([negative, self.match], self.case)
        self.resolve()
        self.assertEqual(self.case.status, "Resolved")
        self.case = self.save([negative], self.case)
        self.assertEqual(self.case.status, "Open")
        self.assertEqual(self.case.events.first().event_type, Event.Type.REOPENED)

    def test_discovered_and_validation(self):
        self.resolve()
        new = self.make_match("new")
        self.case = self.save([self.match, new], self.case)
        self.assertIsNone(self.case.resolved_at)
        self.assertFalse(self.case.can_resolve())
        new.refresh_from_db()
        confirm_discovered_match(profile=self.profile, match_id=new.pk,
                                 revision=resource_revision(self.resource, [new]),
                                 status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertEqual(self.case.events.first().event_type, Event.Type.VALIDATION)
        self.assertTrue(self.case.can_resolve())

    def test_match_reopening_and_unrelated_action(self):
        self.resolve()
        unrelated = self.make_match("outside", Match.ValidationStatus.CONFIRMED_POSITIVE)
        count = Event.objects.count()
        for match in (unrelated, self.match):
            match.refresh_from_db()
            update_match_resolution(profile=self.profile, match_id=match.pk, action="reopen",
                                    note="private note", revision=resource_revision(self.resource, [match]))
            if match == unrelated:
                self.assertEqual(Event.objects.count(), count)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(Event.objects.count(), count + 2)
        self.assertNotContains(self.client.get(self.url), "private note")

    def test_attribute_cascade_reopens(self):
        self.resolve()
        self.match.attribute.delete()
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertTrue(self.case.events.filter(event_type=Event.Type.DETACHED).exists())
        self.profile.delete()
        self.assertFalse(Event.objects.exists())

    def test_manual_correction_backdating_and_ties(self):
        url = self.url + "events/"
        self.assertContains(self.client.get(url), "Record action")
        for kind, message in (("created", "valid choice"), ("comment", "manual action")):
            self.assertContains(self.client.post(url, {"event_type": kind}), message)
        for text in ("<script>", "Correction"):
            self.assertRedirects(self.client.post(url, dict(
                event_type="comment", comment=text, occurred_at="2020-01-01T10:00",
            )), self.url)
        self.assertEqual(list(self.case.events.values_list("comment", flat=True)),
                         ["", "", "Correction", "<script>"])
        self.assertContains(self.client.get(self.url), "&lt;script&gt;")
        self.assertEqual(self.case.events.filter(source="manual").count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Event.objects.create(event_type="comment", source="manual", occurred_at=timezone.now())

    def test_scope_and_csrf(self):
        foreign = Profile.objects.create(owner=User.objects.create(username="other"), display_name="Other")
        with self.assertRaises(ValidationError):
            add_action(profile=foreign, case_id=self.case.pk, event_type="other")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url + "events/", {"event_type": "other"}).status_code, 403)
        self.client.force_login(foreign.owner)
        for path in ("", "edit/", "delete/", "events/", "resolution/"):
            self.assertEqual(self.client.post(self.url + path, {"event_type": "other"}).status_code,
                             404 if path else 405)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.post("/cases/new/", {"matches": [self.match.pk], "title": "Forged"})
        self.assertFalse(foreign.cases.exists())

    def test_event_failure_rolls_back(self):
        with patch("oblivio.case_services._automatic", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.resolve()
            with self.assertRaises(IntegrityError):
                self.save([], self.case)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(self.case.matches.count(), 1)

    def test_explicit_reopen_and_communication_actions(self):
        for action in ("resolve", "reopen"):
            self.assertRedirects(self.client.post(self.url + "resolution/", {"action": action}), self.url)
        self.assertEqual(self.case.events.first().event_type, Event.Type.REOPENED)
        for kind in ("request_sent", "reminder_sent", "response_received", "other"):
            self.assertRedirects(self.client.post(self.url + "events/", {
                "event_type": kind, "source": "auto",
            }), self.url)
            self.assertEqual(self.case.events.first().source, Event.Source.MANUAL)
            self.assertEqual(self.case.events.first().event_type, kind)

    def test_duplicate_assignment_and_discovery_block_resolution(self):
        with self.assertRaises(ValidationError):
            self.save([self.match])
        discovered = self.make_match("pending")
        self.case = self.save([self.match, discovered], self.case)
        with self.assertRaises(ValidationError):
            self.resolve()
        self.assertEqual(self.profile.cases.count(), 1)
