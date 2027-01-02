from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.utils import timezone

from oblivio.models import Case, Event, Match, Profile, User

from .helpers import editor_payload, route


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
        case = case or Case(profile=self.profile)
        rows = list(case.available_matches())
        case.edit(title="Erasure", description="", matches=matches,
                  visible={row.pk for row in rows}, revision=case.selection_revision(rows))
        return case

    def resolve(self):
        self.case.change_resolution("resolve")
        self.case.refresh_from_db()

    def test_create_edit_and_delete(self):
        response = self.client.post("/cases/new/", {"title": "Empty", "revision": self.client.get("/cases/new/").context["form"].initial["revision"]})
        empty = Case.objects.get(title="Empty")
        self.assertRedirects(response, f"/cases/{empty.pk}/")
        self.assertFalse(empty.can_resolve())
        self.assertContains(self.client.get("/cases/"), "Empty")
        self.assertContains(self.client.get(self.url + "edit/"), "checked")
        other = self.make_match("other")
        form = dict(title="Group", matches=[self.match.pk, other.pk],
                    revision=self.client.get(self.url + "edit/").context["form"].initial["revision"])
        self.assertRedirects(self.client.post(self.url + "edit/", form), self.url)
        self.assertEqual(self.case.matches.count(), 2)
        self.assertContains(self.client.post(self.url + "edit/", form), "Reload")
        self.assertContains(self.client.get(self.url + "delete/"), "detached")
        self.assertRedirects(self.client.post(self.url + "delete/"), "/cases/")
        self.assertFalse(Event.objects.filter(case=self.case).exists())
        self.assertEqual(Match.objects.filter(case=None).count(), 2)

    def test_case_detail_uses_inventory_cards_and_action_icons(self):
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "widgets/resource_card.html")
        self.assertTemplateUsed(response, "widgets/match_summary.html")
        self.assertContains(response, "resource-card")
        self.assertContains(response, "match-line")
        for icon in ("bi-pencil", "bi-envelope", "bi-check-circle", "bi-trash", "bi-plus-lg"):
            self.assertContains(response, icon)
        self.assertContains(response, "Add an event to the timeline")
        self.assertContains(response, "text-nowrap", count=5)
        self.assertNotContains(response, "oblivio-action")
        self.assertNotContains(response, "Communication entries are personal records")
        self.assertNotContains(response, "To resolve, confirm all discovered matches")

    def test_quick_validation_returns_to_case(self):
        discovered = self.make_match("pending")
        self.case = self.save([self.match, discovered], self.case)
        discovered.refresh_from_db()
        page = self.client.get(self.url)
        self.assertContains(page, f'name="detail" value="case-{self.case.pk}"')
        response = self.client.post(route("match-validation", discovered.pk), {
            "validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE,
            "revision": discovered.revision,
            "detail": f"case-{self.case.pk}",
        })
        self.assertRedirects(response, self.url)

    def test_create_case_preselects_match_from_query(self):
        other = self.make_match("other")
        response = self.client.get("/cases/new/", {"match": other.pk})
        form = response.context["form"]
        self.assertIn(other.pk, form.initial["matches"])
        self.assertIn(other.pk, form.visible)
        revision = form.initial["revision"]

        response = self.client.post(f"/cases/new/?match={other.pk}", {
            "title": "From match", "description": "", "matches": [other.pk], "revision": revision,
        })
        case = Case.objects.get(title="From match")
        self.assertRedirects(response, case.get_absolute_url())
        self.assertEqual(list(case.matches.all()), [other])

    def test_case_preselection_rejects_foreign_match(self):
        foreign_user = User.objects.create(username="foreign-owner")
        foreign_profile = Profile.objects.create(owner=foreign_user, display_name="Foreign")
        foreign_attribute = foreign_profile.attributes.create(kind="alias", value="Foreign secret")
        foreign_resource = foreign_profile.resources.create(url="https://foreign.example/")
        foreign_match = foreign_resource.matches.create(attribute=foreign_attribute)

        response = self.client.get("/cases/new/", {"match": foreign_match.pk})
        self.assertNotIn(foreign_match.pk, response.context["form"].initial["matches"])
        self.assertNotContains(response, "Foreign secret")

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
        new.confirm(profile=self.profile, revision=new.revision, status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.assertEqual(self.case.events.first().event_type, Event.Type.VALIDATION)
        self.assertTrue(self.case.can_resolve())

    def test_match_reopening_and_unrelated_action(self):
        self.resolve()
        unrelated = self.make_match("outside", Match.ValidationStatus.CONFIRMED_POSITIVE)
        count = Event.objects.count()
        for match in (unrelated, self.match):
            match.refresh_from_db()
            match.update_resolution(profile=self.profile, action="reopen", note="private note", revision=match.revision)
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
            Case(pk=self.case.pk, profile=foreign).add_action(event_type="other")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url + "events/", {"event_type": "other"}).status_code, 403)
        self.client.force_login(foreign.owner)
        for path in ("", "edit/", "delete/", "events/", "resolution/"):
            self.assertEqual(self.client.post(self.url + path, {"event_type": "other"}).status_code,
                             404 if path else 405)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.post("/cases/new/", {"matches": [self.match.pk], "title": "Forged",
            "revision": self.client.get("/cases/new/").context["form"].initial["revision"]})
        self.assertFalse(foreign.cases.exists())

    def test_event_failure_rolls_back(self):
        with patch.object(Case, "record", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.resolve()
            self.case.refresh_from_db()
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

    def test_resource_edit_changes_case_history_atomically(self):
        self.resolve()
        unrelated = self.make_match("outside")
        editor = route("resource-edit", self.resource.pk)
        payload = editor_payload(self.client.get(editor).context["form"])
        payload["url"] = "https://new.example/"
        self.assertRedirects(self.client.post(editor, payload), editor)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(list(self.case.events.values_list("event_type", flat=True))[:3],
                         [Event.Type.REOPENED, Event.Type.REOPENED_MATCH, Event.Type.VALIDATION])
        self.assertFalse(self.case.events.filter(metadata__match_id=unrelated.pk).exists())
        self.assertFalse(self.case.events.filter(metadata__status="https://new.example/").exists())

    def test_resource_edit_removal_reopens_case_and_keeps_other_matches(self):
        negative = self.make_match("negative", Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.case = self.save([self.match, negative], self.case)
        self.resolve()
        editor = route("resource-edit", self.resource.pk)
        payload = editor_payload(self.client.get(editor).context["form"])
        payload["attributes"] = [negative.attribute_id]
        payload["confirm_removals"] = "on"
        self.assertRedirects(self.client.post(editor, payload), editor)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(list(self.case.matches.values_list("pk", flat=True)), [negative.pk])
        self.assertEqual(list(self.case.events.values_list("event_type", flat=True))[:2],
                         [Event.Type.REOPENED, Event.Type.DETACHED])

    def test_match_delete_rolls_back_if_event_fails(self):
        self.resolve()
        self.match.refresh_from_db()
        with patch.object(Case, "record", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.match.delete_reviewed(profile=self.profile, revision=self.match.revision)
        self.match.refresh_from_db()
        self.case.refresh_from_db()
        self.assertTrue(self.case.resolved_at)
        self.assertEqual(self.match.case_id, self.case.pk)
        self.match.delete_reviewed(profile=self.profile, revision=self.match.revision)
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(self.case.events.first().event_type, Event.Type.REOPENED)

    def test_resource_and_user_cascades(self):
        self.resolve()
        self.resource.delete()
        self.case.refresh_from_db()
        self.assertIsNone(self.case.resolved_at)
        self.assertEqual(self.case.events.first().event_type, Event.Type.REOPENED)
        self.user.delete()
        self.assertFalse(Case.objects.exists())
        self.assertFalse(Event.objects.exists())

    def test_paginated_membership_preserves_off_page_matches(self):
        other = [self.make_match(f"new-{i}") for i in range(100)]
        last = other[-1]
        edit = self.url + "edit/"
        page_two = self.client.get(edit + "?page=2")
        self.assertEqual(len(page_two.context["form"].visible), 1)
        revision = page_two.context["form"].initial["revision"]
        self.assertRedirects(self.client.post(edit + "?page=2", {
            "title": "Erasure", "matches": [last.pk], "revision": revision,
        }), self.url)
        self.assertEqual(self.case.matches.count(), 2)
        first = self.client.get(edit)
        self.assertEqual(len(first.context["form"].visible), 100)
        payload = {"title": "Erasure", "revision": first.context["form"].initial["revision"]}
        self.assertContains(self.client.post(edit, {**payload, "matches": [last.pk]}), "valid choice")
        self.assertRedirects(self.client.post(edit, payload), self.url)
        self.assertEqual(list(self.case.matches.values_list("pk", flat=True)), [last.pk])

    def test_stale_selection_rejected_after_match_loss(self):
        edit = self.url + "edit/"
        revision = self.client.get(edit).context["form"].initial["revision"]
        self.match.delete()
        self.assertContains(self.client.post(edit, {"title": "Stale", "revision": revision}), "Reload")
        self.case.refresh_from_db()
        self.assertEqual(self.case.title, "Erasure")

    def test_no_event_for_note_only_edit(self):
        count = self.case.events.count()
        editor = route("resource-edit", self.resource.pk)
        payload = editor_payload(self.client.get(editor).context["form"])
        payload["matches-0-notes"] = "A private note"
        self.assertRedirects(self.client.post(editor, payload), editor)
        self.assertEqual(self.case.events.count(), count)

    def test_timeline_paginates_and_rejects_future_action(self):
        now = timezone.now()
        for i in range(31):
            self.case.add_action(event_type=Event.Type.COMMENT, occurred_at=now, comment=f"Entry {i}")
        self.assertEqual(len(self.client.get(self.url).context["events"]), 30)
        self.assertEqual(self.client.get(self.url).context["events"][0].comment, "Entry 30")
        self.assertEqual(self.client.get(self.url + "?page=2").context["events"][0].comment, "Entry 0")
        with self.assertRaises(ValidationError):
            self.case.add_action(event_type=Event.Type.OTHER, occurred_at=now + timezone.timedelta(days=1))
