from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from django_filters.views import FilterView

from oblivio.models import Case, Match, Profile

from .helpers import InventoryTests, route


class MatchListTests(InventoryTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.attribute = cls.profile.attributes.create(
            kind="email", value="private@example.invalid", label="Confidential label"
        )

    def setUp(self):
        super().setUp()
        self.url = route("match-list")

    def create_match(self, url, **kwargs):
        resource = self.profile.resources.create(url=url)
        return Match.objects.create(resource=resource, attribute=self.attribute, **kwargs)

    def match_ids(self, response):
        return [
            match.pk
            for group in response.context["resource_groups"]
            for match in group["matches"]
        ]

    def test_empty_state_and_onboarding(self):
        response = self.client.get(self.url)
        self.assertIsInstance(response.context["view"], FilterView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/matches.html")
        self.assertShows(response, "No matches to display.", route("match-create"), "Add matches")
        self.assertNotContains(response, "New case")
        self.assertNotContains(response, "foreign.example")
        self.assertRedirects(self.client.get(route("foundation")), self.url)

    def test_resources_are_grouped_and_sensitive_values_stay_hidden(self):
        own = self.create_match("https://own.example/<script>synthetic</script>", notes="Private note")
        own_resource = own.resource
        other_attribute = self.profile.attributes.create(kind="alias", value="Second private value")
        Match.objects.create(resource=own_resource, attribute=other_attribute)
        Match.objects.create(resource=self.foreign_resource, attribute=self.attribute)
        unsafe_resource = self.profile.resources.create(url="https://unsafe.example/")
        Match.objects.create(resource=unsafe_resource, attribute=self.foreign_attribute)

        response = self.client.get(self.url, {"profile": self.foreign.pk, "owner": self.other.pk})
        self.assertShows(response, "own.example", "Email", "Source", 'title="Open source"')
        self.assertNotContains(response, ">https://own.example/", html=False)
        for sensitive in (
            "foreign.example", "unsafe.example", "Foreign private value", "Second private value",
            "private@example.invalid", "Confidential label", "Private note", "<script>synthetic</script>",
        ):
            self.assertNotContains(response, sensitive)
        self.assertEqual(len(response.context["resource_groups"]), 1)
        self.assertEqual(len(self.match_ids(response)), 2)
        self.assertNotIn("table", response.context)

    def test_resource_name_omits_www_and_uses_source_button(self):
        match = self.create_match("https://www.own.example/path")
        response = self.client.get(self.url)
        self.assertEqual(match.resource.hostname, "own.example")
        self.assertContains(response, "<strong>own.example</strong>", html=True)
        self.assertNotContains(response, "<strong>www.own.example</strong>", html=True)
        self.assertContains(response, f'href="{match.resource.url}"')
        self.assertShows(response, 'title="Open source"', "Source", "bi-box-arrow-up-right")
        self.assertNotContains(response, ">https://www.own.example/path", html=False)

    def test_confirmed_negative_is_visible_by_default_and_explicitly_filterable(self):
        positive = self.create_match("https://positive.example/", validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)
        negative = self.create_match("https://negative.example/", validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        removed = self.create_match(
            "https://removed.example/",
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            resolved_at=timezone.now(),
        )

        response = self.client.get(self.url)
        self.assertEqual(response.context["match_count"], 3)
        self.assertEqual(set(self.match_ids(response)), {positive.pk, negative.pk, removed.pk})
        self.assertContains(response, "negative.example")
        self.assertContains(response, "All validations")
        self.assertNotContains(response, "All except confirmed negative")
        self.assertContains(response, 'value="confirmed_negative"')

        response = self.client.get(self.url, {"validation_status": "confirmed_negative"})
        self.assertEqual(self.match_ids(response), [negative.pk])
        self.assertContains(response, 'value="confirmed_negative" selected')
        self.assertContains(response, "negative.example")

    def test_quick_filters_are_reflected_in_the_filter_widget(self):
        discovered = self.create_match("https://discovered.example/")
        positive = self.create_match(
            "https://positive.example/", validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE
        )
        removed = self.create_match(
            "https://removed.example/",
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            resolved_at=timezone.now(),
        )

        response = self.client.get(self.url, {"validation_status": "review"})
        self.assertEqual(self.match_ids(response), [discovered.pk])
        self.assertContains(response, 'value="review" selected')
        self.assertNotContains(response, '<details class="dropdown filter-dropdown d-inline-block" open>')
        self.assertContains(response, 'href="?validation_status=review"')

        response = self.client.get(self.url, {"removal": "not_removed"})
        self.assertEqual(self.match_ids(response), [positive.pk])
        self.assertContains(response, 'value="not_removed" selected')

        response = self.client.get(self.url, {"removal": "removed"})
        self.assertEqual(self.match_ids(response), [removed.pk])
        self.assertContains(response, 'value="removed" selected')

    def test_case_filter_and_active_filters_are_visible(self):
        unassigned = self.create_match("https://unassigned.example/")
        assigned = self.create_match("https://assigned.example/")
        case = Case.objects.create(profile=self.profile, title="Erasure")
        assigned.case = case
        assigned.save(update_fields=["case"])

        response = self.client.get(self.url, {"case": "unassigned", "url": "unassigned"})
        self.assertEqual(self.match_ids(response), [unassigned.pk])
        self.assertContains(response, 'value="unassigned" selected')
        self.assertContains(response, 'value="unassigned"')
        self.assertContains(response, 'name="url"')
        self.assertContains(response, "open")

        response = self.client.get(self.url, {"case": "assigned"})
        self.assertEqual(self.match_ids(response), [assigned.pk])

    def test_validation_icons_and_case_information_are_compact_and_scoped_to_resource(self):
        positive = self.create_match(
            "https://positive.example/", validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE
        )
        negative_attribute = self.profile.attributes.create(kind="phone", value="0102030405")
        negative = Match.objects.create(
            resource=positive.resource,
            attribute=negative_attribute,
            validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE,
        )
        case = Case.objects.create(profile=self.profile, title="Erasure")
        positive.case = case
        positive.save(update_fields=["case"])

        response = self.client.get(self.url)
        self.assertContains(response, "resource-card")
        self.assertContains(response, "match-line")
        self.assertContains(response, "btn btn-success")
        self.assertContains(response, "btn btn-outline-danger")
        self.assertContains(response, "btn btn-danger")
        self.assertContains(response, "btn btn-outline-success")
        self.assertContains(response, "bi-hand-thumbs-up-fill")
        self.assertContains(response, "bi-hand-thumbs-down-fill")
        self.assertContains(response, "bi-box-arrow-up-right")
        self.assertContains(response, 'target="_blank"')
        self.assertContains(response, case.get_absolute_url())
        self.assertContains(response, "bi-briefcase")
        self.assertContains(response, '<details class="resource-matches" open>')
        self.assertContains(response, '<span class="badge text-bg-info">Online</span>')
        self.assertNotContains(response, ">Open case #")
        self.assertNotContains(response, "1 to review")
        self.assertNotContains(response, "1 to erase")
        self.assertNotContains(response, '<span class="small text-secondary">Not applicable</span>')
        self.assertNotContains(response, '<span class="small text-secondary">Not removed</span>')
        self.assertNotContains(response, "Confirmed negative matches are hidden by default")
        self.assertRegex(
            response.content.decode(),
            r'<article class="list-group-item match-line"[^>]*>\s*<div[^>]*>\s*<span class="text-secondary small">#2</span>',
        )
        group = response.context["resource_groups"][0]
        self.assertEqual(group["cases"], [case])
        self.assertEqual(group["unassigned_count"], 1)
        self.assertEqual({positive.pk, negative.pk}, {match.pk for match in group["matches"]})

    def test_pagination_is_by_resource_and_ignores_forged_page_size(self):
        matches = [self.create_match(f"https://own.example/{i:02d}/") for i in range(12)]
        page_one = self.client.get(self.url)
        page_two = self.client.get(self.url, {"page": 2, "per_page": "1000000"})
        self.assertEqual(len(page_one.context["resource_groups"]), 10)
        self.assertEqual(len(page_two.context["resource_groups"]), 2)
        self.assertContains(page_one, '<details class="resource-matches" open>', count=10)
        self.assertContains(page_two, '<details class="resource-matches" open>', count=2)
        self.assertEqual(page_one.context["page"].paginator.count, 12)
        self.assertEqual(
            {match.pk for match in matches} - set(self.match_ids(page_one)) - set(self.match_ids(page_two)),
            set(),
        )
        self.assertNotContains(page_one, "foreign.example")

    def test_anonymous_access_and_profile_fail_closed(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse("login") + "?next=" + self.url)
        self.client.force_login(get_user_model().objects.create_user(username="no-inventory-profile"))
        response = self.client.get(self.url)
        self.assertShows(response, "Create your profile to start recording exposures.", route("profile"))
        self.assertNotContains(response, "foreign.example")

        self.client.force_login(self.user)
        Profile.objects.create(owner=self.user, display_name="Second")
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_list_is_read_only_and_cancel_creation_returns_to_list(self):
        self.assertEqual(self.client.post(self.url, {"resource": self.foreign_resource.pk}).status_code, 405)
        response = self.client.get(route("match-create"))
        self.assertContains(response, f'href="{self.url}">Cancel</a>', html=False)
