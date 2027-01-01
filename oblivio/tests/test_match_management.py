import re
from html import unescape
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DeleteView, UpdateView

from oblivio.models import Match, Profile, ProfileAttribute, Resource
from oblivio.services import delete_match, resource_revision, update_match_resolution


class MatchManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username="management-owner")
        cls.other = User.objects.create_user(username="management-other")
        cls.profile = Profile.objects.create(owner=cls.user, display_name="Owner")
        cls.foreign = Profile.objects.create(owner=cls.other, display_name="Other")
        cls.email = ProfileAttribute.objects.create(
            profile=cls.profile, kind="email", value="personal@example.invalid"
        )
        cls.phone = ProfileAttribute.objects.create(profile=cls.profile, kind="phone", value="0123456789")
        cls.alias = ProfileAttribute.objects.create(profile=cls.profile, kind="alias", value="Alias")
        cls.foreign_attribute = ProfileAttribute.objects.create(
            profile=cls.foreign, kind="email", value="foreign-private@example.invalid"
        )
        cls.resource = Resource.objects.create(profile=cls.profile, url="https://own.example/")
        cls.other_resource = Resource.objects.create(profile=cls.profile, url="https://other.example/")
        cls.foreign_resource = Resource.objects.create(profile=cls.foreign, url="https://foreign.example/")
        now = timezone.now()
        cls.positive = Match.objects.create(
            resource=cls.resource, attribute=cls.email,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=now, notes="Original note",
        )
        cls.negative = Match.objects.create(
            resource=cls.resource, attribute=cls.phone,
            validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE, validation_at=now,
        )
        cls.discovered = Match.objects.create(resource=cls.resource, attribute=cls.alias)
        cls.removed = Match.objects.create(
            resource=cls.other_resource, attribute=cls.email,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            validation_at=now, resolved_at=now, notes="Prior removal note",
        )
        cls.foreign_match = Match.objects.create(
            resource=cls.foreign_resource, attribute=cls.foreign_attribute,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE, validation_at=now,
        )

    def setUp(self):
        self.client.force_login(self.user)
        self.list_url = reverse("oblivio:match-list")

    def action_url(self, match, action):
        return reverse(f"oblivio:match-{action}", args=[match.pk])

    def revision(self, match):
        match.refresh_from_db()
        return resource_revision(match.resource, [match])

    def resolution_payload(self, match, action="remove", note="Reviewed manually", **overrides):
        return {"revision": self.revision(match), "action": action, "note": note, **overrides}

    def filtered_ids(self, **filters):
        response = self.client.get(self.list_url, filters)
        self.assertEqual(response.status_code, 200)
        return {row.record.pk for row in response.context["table"].paginated_rows}, response

    def test_filter_combinations_count_clear_and_no_private_query_fields(self):
        ids, response = self.filtered_ids(kind="email", validation_status="confirmed_positive")
        self.assertEqual(ids, {self.positive.pk, self.removed.pk})
        self.assertTemplateUsed(response, "widgets/filters.html")
        self.assertContains(response, "2<span class=\"visually-hidden\"> active filters")
        self.assertContains(response, 'href="/matches/">Clear</a>')
        self.assertNotContains(response, "personal@example.invalid")
        self.assertNotContains(response, "foreign-private@example.invalid")
        ids, response = self.filtered_ids(
            kind="email", validation_status="confirmed_positive", removal="removed"
        )
        self.assertEqual(ids, {self.removed.pk})
        self.assertContains(response, "3<span class=\"visually-hidden\"> active filters")
        ids, _ = self.filtered_ids()
        self.assertEqual(ids, {self.positive.pk, self.negative.pk, self.discovered.pk, self.removed.pk})

    def test_plain_text_url_and_site_filters_combine_and_count(self):
        url_match = Match.objects.create(
            resource=Resource.objects.create(
                profile=self.profile, url="https://News.Example/path/OWN.example?search=ALPHA"
            ), attribute=self.email,
        )
        ids, response = self.filtered_ids(url="  alpha  ")
        self.assertEqual(ids, {url_match.pk})
        self.assertContains(response, 'name="url"')
        self.assertContains(response, 'name="site"')
        self.assertContains(response, '1<span class="visually-hidden"> active filter')
        ids, _ = self.filtered_ids(url="OWN.EXAMPLE")
        self.assertEqual(ids, {self.positive.pk, self.negative.pk, self.discovered.pk, url_match.pk})
        ids, _ = self.filtered_ids(site="OWN.EXAMPLE")
        self.assertEqual(ids, {self.positive.pk, self.negative.pk, self.discovered.pk})
        ids, response = self.filtered_ids(url="alpha", site="NEWS", kind="email")
        self.assertEqual(ids, {url_match.pk})
        self.assertContains(response, '3<span class="visually-hidden"> active filters')
        ids, response = self.filtered_ids(url="  ", site="  ")
        self.assertEqual(len(ids), 5)
        self.assertNotContains(response, 'active filter')
        ids, _ = self.filtered_ids(site="FOREIGN")
        self.assertFalse(ids)
        ids, _ = self.filtered_ids(url="FOREIGN")
        self.assertFalse(ids)

    def test_site_is_literal_hostname_only_including_ipv6(self):
        special = Match.objects.create(
            resource=Resource.objects.create(
                profile=self.profile, url="https://news.example:8443/path?query=own.example"
            ), attribute=self.email,
        )
        ipv6 = Match.objects.create(
            resource=Resource.objects.create(
                profile=self.profile, url="http://[2001:DB8::1]:9090/"
            ), attribute=self.email,
        )
        for query, expected in (
            ("NEWS.EX", {special.pk}), ("8443", set()), ("path", set()),
            ("news.example:8443", set()), ("news.example/path", set()),
            ("news.*", set()), ("2001:db8", {ipv6.pk}), ("9090", set()),
            ("2001:db8::1", {ipv6.pk}), ("own.example", {self.positive.pk, self.negative.pk, self.discovered.pk}),
        ):
            with self.subTest(query=query):
                ids, _ = self.filtered_ids(site=query)
                self.assertEqual(ids, expected)
        ids, _ = self.filtered_ids(url="8443")
        self.assertEqual(ids, {special.pk})
        ids, _ = self.filtered_ids(url="%")
        self.assertFalse(ids)

    def test_removal_filters_distinguish_negative_discovered_and_positive(self):
        for state, expected in (
            ("removed", {self.removed.pk}),
            ("not_removed", {self.positive.pk}),
            ("not_applicable", {self.negative.pk, self.discovered.pk}),
        ):
            with self.subTest(state=state):
                ids, _ = self.filtered_ids(removal=state)
                self.assertEqual(ids, expected)
        ids, response = self.filtered_ids(validation_status="confirmed_negative", removal="removed")
        self.assertFalse(ids)
        self.assertContains(response, "No matches match these filters.")

    def test_invalid_filters_fail_closed_and_open_panel(self):
        for data in ({"kind": "bogus"}, {"validation_status": "removed"}, {"removal": "bogus"}):
            ids, response = self.filtered_ids(**data)
            self.assertFalse(ids)
            self.assertTrue(response.context["match_filter"].form.errors)
            self.assertContains(response, 'class="dropdown filter-dropdown d-inline-block" open')
            self.assertContains(response, "No matches match these filters.")

    def test_pagination_preserves_active_filter_and_excludes_foreign_matches(self):
        Match.objects.bulk_create([
            Match(resource=Resource.objects.create(profile=self.profile, url=f"https://own.example/{i}"),
                  attribute=self.email, validation_status=Match.ValidationStatus.DISCOVERED)
            for i in range(28)
        ])
        criteria = {"kind": "email", "url": "own.example", "site": "OWN"}
        response = self.client.get(self.list_url, criteria)
        self.assertEqual(response.context["table"].paginator.count, 29)
        for name, value in criteria.items():
            self.assertContains(response, f"{name}={value}")
        next_page = self.client.get(self.list_url, {**criteria, "page": 2})
        self.assertEqual(len(next_page.context["table"].paginated_rows), 4)
        self.assertNotContains(next_page, "foreign.example")

    def test_removal_is_always_visible_and_only_enabled_when_applicable(self):
        response = self.client.get(self.list_url)
        for match in (self.positive, self.removed):
            self.assertContains(response, self.action_url(match, "resolution"))
        for match in (self.negative, self.discovered, self.foreign_match):
            self.assertNotContains(response, self.action_url(match, "resolution"))
        self.assertContains(response, 'title="Mark removed"', count=4)
        self.assertContains(response, 'disabled aria-label="Mark removed"', count=3)
        self.assertContains(response, 'title="Reopen"', count=1)
        self.assertContains(response, self.action_url(self.negative, "delete"))
        detail = self.client.get(self.action_url(self.positive, "detail"))
        self.assertContains(detail, "Mark removed")
        self.assertContains(detail, "Delete match")
        for match in (self.negative, self.discovered, self.removed):
            detail = self.client.get(self.action_url(match, "detail"))
            self.assertContains(detail, '<button type="button" class="btn btn-outline-primary oblivio-action" disabled><span class="bi bi-check-circle" aria-hidden="true"></span> Mark removed</button>', html=True)
        self.assertContains(self.client.get(self.action_url(self.removed, "detail")), "Reopen")

    def test_quick_validation_forms_confirm_directly_and_preserve_filters(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        second = Match.objects.create(resource=self.other_resource, attribute=self.alias, notes="Keep note")
        self.discovered.notes = "Keep discovery note"
        self.discovered.save(update_fields=["notes", "updated_at"])
        criteria = "site=example&validation_status=discovered&page=1"
        for match, status in ((self.discovered, Match.ValidationStatus.CONFIRMED_POSITIVE),
                              (second, Match.ValidationStatus.CONFIRMED_NEGATIVE)):
            with self.subTest(status=status):
                page = client.get(f"{self.list_url}?{criteria}")
                action = self.action_url(match, "validation")
                # Submit the actual rendered form's hidden revision and CSRF token.
                markup = re.search(
                    rf'<form method="post" action="{re.escape(action)}([^"]*)"[^>]*>(.*?)</form>',
                    page.content.decode(), re.DOTALL,
                )
                self.assertIsNotNone(markup)
                query, form = markup.groups()
                self.assertIn("bi-hand-thumbs-up", form)
                self.assertIn("bi-hand-thumbs-down", form)
                revision = re.search(r'name="revision" value="([^"]+)"', form).group(1)
                token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', form).group(1)
                self.assertEqual(revision, self.revision(match))
                note = match.notes
                with patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")):
                    response = client.post(action + unescape(query), {
                        "validation_status": status, "revision": revision, "csrfmiddlewaretoken": token,
                    })
                self.assertRedirects(response, f"{self.list_url}?{criteria}", fetch_redirect_response=False)
                match.refresh_from_db()
                self.assertEqual(match.validation_status, status)
                self.assertIsNotNone(match.validation_at)
                self.assertIsNone(match.resolved_at)
                self.assertEqual(match.notes, note)
                self.assertNotContains(client.get(f"{self.list_url}?{criteria}"), action)
        page = client.get(self.list_url)
        self.assertNotContains(page, 'aria-label="Confirm discovered match"')
        self.assertContains(page, 'title="Mark removed"', count=5)
        self.assertContains(page, 'disabled aria-label="Mark removed"', count=3)

    def test_quick_validation_rejects_stale_invalid_and_already_confirmed_requests(self):
        url = self.action_url(self.discovered, "validation")
        revision = self.revision(self.discovered)
        for data in (
            {"revision": revision, "validation_status": "discovered"},
            {"revision": "bad", "validation_status": "confirmed_positive"},
            {"revision": revision, "validation_status": "unknown"},
        ):
            response = self.client.post(url, data, follow=True)
            self.assertContains(response, "Invalid validation request")
            self.assertContains(response, 'class="alert alert-danger"')
        Match.objects.filter(pk=self.discovered.pk).update(notes="Concurrent edit")
        response = self.client.post(url, {"revision": revision, "validation_status": "confirmed_positive"}, follow=True)
        self.assertContains(response, "Reload the page")
        self.discovered.refresh_from_db()
        self.assertEqual(self.discovered.validation_status, Match.ValidationStatus.DISCOVERED)
        self.assertEqual(self.discovered.notes, "Concurrent edit")
        for match in (self.positive, self.negative, self.removed):
            original = (match.validation_status, match.validation_at, match.resolved_at, match.notes)
            response = self.client.post(self.action_url(match, "validation"), {
                "revision": self.revision(match), "validation_status": "confirmed_negative",
            }, follow=True)
            self.assertContains(response, "Only discovered matches")
            match.refresh_from_db()
            self.assertEqual((match.validation_status, match.validation_at, match.resolved_at, match.notes), original)

    def test_quick_validation_is_post_csrf_and_profile_scoped(self):
        url = self.action_url(self.discovered, "validation")
        payload = {"revision": self.revision(self.discovered), "validation_status": "confirmed_positive"}
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(Client().post(url, payload), reverse("login") + "?next=" + url, fetch_redirect_response=False)
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.user)
        self.assertEqual(secure.post(url, payload).status_code, 403)
        cross = Match.objects.create(resource=self.resource, attribute=self.foreign_attribute)
        for foreign in (self.foreign_match, cross):
            self.assertEqual(self.client.post(self.action_url(foreign, "validation"), {
                "revision": self.revision(foreign), "validation_status": "confirmed_positive",
            }).status_code, 404)
        Profile.objects.create(owner=self.user, display_name="Ambiguous profile")
        self.assertEqual(self.client.post(url, payload).status_code, 404)
        self.discovered.refresh_from_db()
        self.assertEqual(self.discovered.validation_status, Match.ValidationStatus.DISCOVERED)

    def test_mark_removed_and_reopen_require_note_and_preserve_validation(self):
        url = self.action_url(self.positive, "resolution")
        response = self.client.get(url)
        self.assertIsInstance(response.context["view"], UpdateView)
        self.assertTemplateUsed(response, "widgets/form.html")
        self.assertContains(response, "Mark match removed")
        self.assertContains(response, 'name="note"')
        self.positive.refresh_from_db()
        self.assertIsNone(self.positive.resolved_at)
        original_validation = self.positive.validation_at
        invalid = self.client.post(url, self.resolution_payload(self.positive, note="   "))
        self.assertEqual(invalid.status_code, 200)
        self.assertTrue(invalid.context["form"].errors)
        self.positive.refresh_from_db()
        self.assertIsNone(self.positive.resolved_at)
        with patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")):
            response = self.client.post(url, self.resolution_payload(self.positive, note="<script>Removed</script>"))
        self.assertRedirects(response, self.action_url(self.positive, "detail"), fetch_redirect_response=False)
        self.positive.refresh_from_db()
        self.assertEqual(self.positive.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.assertEqual(self.positive.validation_at, original_validation)
        self.assertIsNotNone(self.positive.resolved_at)
        self.assertIn("Original note", self.positive.notes)
        self.assertIn("Marked removed", self.positive.notes)
        detail = self.client.get(self.action_url(self.positive, "detail"))
        self.assertContains(detail, "&lt;script&gt;Removed&lt;/script&gt;")
        self.assertNotContains(detail, "<script>Removed</script>")
        self.assertContains(self.client.get(url), "Reopen match")
        response = self.client.post(url, self.resolution_payload(self.positive, action="reopen", note="Found again"))
        self.assertRedirects(response, self.action_url(self.positive, "detail"))
        self.positive.refresh_from_db()
        self.assertIsNone(self.positive.resolved_at)
        self.assertEqual(self.positive.validation_at, original_validation)
        self.assertIn("Reopened", self.positive.notes)
        self.assertIn("Found again", self.positive.notes)

    def test_nonpositive_wrong_action_and_stale_resolution_do_not_mutate(self):
        for match in (self.negative, self.discovered):
            self.assertEqual(self.client.get(self.action_url(match, "resolution")).status_code, 404)
            self.assertEqual(self.client.post(
                self.action_url(match, "resolution"), self.resolution_payload(match)
            ).status_code, 404)
            with self.assertRaises(ValidationError):
                update_match_resolution(
                    profile=self.profile, match_id=match.pk, revision=self.revision(match),
                    action="remove", note="Cannot remove",
                )
        url = self.action_url(self.positive, "resolution")
        response = self.client.post(url, self.resolution_payload(self.positive, action="reopen"))
        self.assertContains(response, "not available for the current match state")
        self.positive.refresh_from_db()
        self.assertIsNone(self.positive.resolved_at)
        payload = self.resolution_payload(self.positive)
        Match.objects.filter(pk=self.positive.pk).update(notes="Concurrent edit")
        self.assertContains(self.client.post(url, payload), "Reload the page")
        self.positive.refresh_from_db()
        self.assertEqual(self.positive.notes, "Concurrent edit")
        self.assertIsNone(self.positive.resolved_at)

    def test_deletion_is_confirmed_and_preserves_resource_attribute_and_siblings(self):
        url = self.action_url(self.positive, "delete")
        response = self.client.get(url)
        self.assertIsInstance(response.context["view"], DeleteView)
        self.assertContains(response, "permanently deleted")
        self.assertContains(response, 'name="revision"')
        self.assertTrue(Match.objects.filter(pk=self.positive.pk).exists())
        self.assertEqual(self.client.post(url, {}).status_code, 200)
        self.assertTrue(Match.objects.filter(pk=self.positive.pk).exists())
        self.assertRedirects(self.client.post(url, {"revision": self.revision(self.positive)}), self.list_url)
        self.assertFalse(Match.objects.filter(pk=self.positive.pk).exists())
        self.assertTrue(Resource.objects.filter(pk=self.resource.pk).exists())
        self.assertTrue(ProfileAttribute.objects.filter(pk=self.email.pk).exists())
        self.assertTrue(Match.objects.filter(pk=self.negative.pk).exists())
        self.assertTrue(Match.objects.filter(pk=self.foreign_match.pk).exists())

    def test_confirmation_escapes_url_and_rejects_an_ambiguous_profile(self):
        Resource.objects.filter(pk=self.resource.pk).update(url="https://own.example/<script>test</script>")
        response = self.client.get(self.action_url(self.positive, "delete"))
        self.assertContains(response, "&lt;script&gt;test&lt;/script&gt;")
        self.assertNotContains(response, "<script>test</script>")
        positive_url = self.action_url(self.positive, "resolution")
        self.assertContains(self.client.get(positive_url), "&lt;script&gt;test&lt;/script&gt;")
        Profile.objects.create(owner=self.user, display_name="Second")
        self.assertEqual(self.client.get(positive_url).status_code, 404)
        self.assertEqual(self.client.get(self.action_url(self.positive, "delete")).status_code, 404)
        self.assertTrue(Match.objects.filter(pk=self.positive.pk).exists())

    def test_stale_delete_is_rejected(self):
        revision = self.revision(self.positive)
        Match.objects.filter(pk=self.positive.pk).update(notes="New note")
        response = self.client.post(self.action_url(self.positive, "delete"), {"revision": revision})
        self.assertContains(response, "Reload the page")
        self.assertTrue(Match.objects.filter(pk=self.positive.pk).exists())

    def test_actions_are_scoped_csrf_protected_and_reject_inconsistent_matches(self):
        cross = Match.objects.create(
            resource=self.resource, attribute=self.foreign_attribute,
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
        )
        for match in (self.foreign_match, cross):
            for action in ("resolution", "delete"):
                url = self.action_url(match, action)
                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, self.resolution_payload(match)).status_code, 404)
        with self.assertRaises(ValidationError):
            delete_match(profile=self.profile, match_id=self.foreign_match.pk, revision=self.revision(self.foreign_match))
        with self.assertRaises(ValidationError):
            update_match_resolution(
                profile=self.profile, match_id=self.foreign_match.pk, revision=self.revision(self.foreign_match),
                action="remove", note="Forbidden",
            )
        client = Client(enforce_csrf_checks=True)
        for action in ("resolution", "delete"):
            url = self.action_url(self.positive, action)
            self.assertRedirects(client.get(url), reverse("login") + "?next=" + url)
        client.force_login(self.user)
        for action in ("resolution", "delete"):
            url = self.action_url(self.positive, action)
            self.assertEqual(client.post(url, self.resolution_payload(self.positive)).status_code, 403)
        self.assertTrue(Match.objects.filter(pk=self.positive.pk).exists())
        self.positive.refresh_from_db()
        self.assertIsNone(self.positive.resolved_at)
