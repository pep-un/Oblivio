from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django_tables2 import SingleTableView

from oblivio.models import Match, Profile, ProfileAttribute, Resource


class MatchListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username="inventory-test")
        cls.other = User.objects.create_user(username="inventory-foreign")
        cls.profile = Profile.objects.create(owner=cls.user, display_name="Inventory")
        cls.foreign = Profile.objects.create(owner=cls.other, display_name="Foreign")
        cls.attribute = ProfileAttribute.objects.create(
            profile=cls.profile, kind="email", value="private@example.invalid",
            label="Confidential label",
        )
        cls.foreign_attribute = ProfileAttribute.objects.create(
            profile=cls.foreign, kind="alias", value="Foreign private value"
        )
        cls.foreign_resource = Resource.objects.create(
            profile=cls.foreign, url="https://foreign.example/"
        )
        Match.objects.create(resource=cls.foreign_resource, attribute=cls.foreign_attribute)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("oblivio:match-list")

    def create_match(self, url, **kwargs):
        resource = Resource.objects.create(profile=self.profile, url=url)
        return Match.objects.create(resource=resource, attribute=self.attribute, **kwargs)

    def test_list_reuses_main_and_table_widgets_and_shows_empty_state(self):
        response = self.client.get(self.url)
        self.assertIsInstance(response.context["view"], SingleTableView)
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/matches.html")
        self.assertTemplateUsed(response, "widgets/table.html")
        self.assertContains(response, "No matches yet.")
        self.assertContains(response, reverse("oblivio:match-create"))
        self.assertContains(response, "Add matches")
        self.assertNotContains(response, "foreign.example")
        self.assertRedirects(self.client.get(reverse("oblivio:foundation")), self.url)

    def test_list_exposes_only_columns_in_current_profile_and_escapes_urls(self):
        self.create_match("https://own.example/<script>synthetic</script>", notes="Private note")
        # An inconsistent record cannot expose a foreign attribute or resource;
        # direct database writes do not run Django model validation.
        own_resource = Resource.objects.create(profile=self.profile, url="https://unsafe.example/")
        Match.objects.create(resource=self.foreign_resource, attribute=self.attribute)
        Match.objects.create(resource=own_resource, attribute=self.foreign_attribute)
        response = self.client.get(self.url, {"profile": self.foreign.pk, "owner": self.other.pk})
        self.assertContains(response, "https://own.example/&lt;script&gt;synthetic&lt;/script&gt;")
        self.assertContains(response, "own.example")
        self.assertContains(response, "Email")
        self.assertContains(response, "Discovered")
        for sensitive in (
            "foreign.example", "unsafe.example", "Foreign private value",
            "private@example.invalid", "Confidential label", "Private note",
            "<script>synthetic</script>",
        ):
            self.assertNotContains(response, sensitive)
        self.assertEqual(response.context["table"].page.paginator.count, 1)

    def test_validation_and_removal_are_distinct(self):
        self.create_match("https://positive.example/", validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)
        self.create_match("https://negative.example/", validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.create_match(
            "https://removed.example/",
            validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
            resolved_at=timezone.now(),
        )
        response = self.client.get(self.url)
        self.assertContains(response, '<td class="match-col-validation text-nowrap">Confirmed positive</td>', count=2, html=True)
        self.assertContains(response, '<td class="match-col-validation text-nowrap">Confirmed negative</td>', count=1, html=True)
        self.assertContains(response, ">Removed</td>", count=1)
        self.assertContains(response, ">Not removed</td>", count=1)
        self.assertContains(response, ">Not applicable</td>", count=1)

    def test_match_column_widths_are_applied_to_headers_and_cells(self):
        self.create_match("https://own.example/long-url", validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)
        response = self.client.get(self.url)
        css = Path(finders.find("oblivio.css")).read_text()
        for column, width in (
            ("match-col-type", "10rem"),
            ("match-col-validation", "13rem"),
            ("match-col-removal", "10rem"),
        ):
            with self.subTest(column=column):
                self.assertContains(response, column, count=2)
                self.assertIn(f".{column} {{\n    min-width: {width};", css)
        self.assertContains(response, "table-responsive")

    def test_pagination_is_stable_and_only_includes_the_current_profile(self):
        matches = [self.create_match(f"https://own.example/match-{i:02d}/") for i in range(27)]
        page_one = self.client.get(self.url)
        page_two = self.client.get(self.url, {"page": 2})
        for response, expected in ((page_one, list(reversed(matches[2:]))), (page_two, list(reversed(matches[:2])))):
            table = response.context["table"]
            self.assertEqual(table.paginator.count, 27)
            self.assertEqual([row.record.pk for row in table.paginated_rows], [match.pk for match in expected])
        self.assertContains(page_one, "?page=2")
        self.assertNotContains(page_one, "https://own.example/match-00/")
        self.assertContains(page_two, "https://own.example/match-00/")
        self.assertNotContains(page_two, "foreign.example")

        # A forged page-size parameter cannot produce an unbounded or invalid page.
        for size in ("-1", "1000000"):
            response = self.client.get(self.url, {"per_page": size, "page": "not-a-page"})
            self.assertEqual(len(response.context["table"].paginated_rows), 25)

    def test_anonymous_access_is_denied_and_no_profile_has_onboarding(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), reverse("login") + "?next=" + self.url)
        self.client.force_login(get_user_model().objects.create_user(username="no-inventory-profile"))
        response = self.client.get(self.url)
        self.assertContains(response, "Create your profile to start recording exposures.")
        self.assertContains(response, reverse("oblivio:profile"))
        self.assertNotContains(response, "foreign.example")

    def test_ambiguous_profile_fails_closed(self):
        Profile.objects.create(owner=self.user, display_name="Second")
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_list_is_read_only(self):
        self.assertEqual(self.client.post(self.url, {"resource": self.foreign_resource.pk}).status_code, 405)
        self.assertEqual(Match.objects.count(), 1)

    def test_cancel_creation_returns_to_list(self):
        response = self.client.get(reverse("oblivio:match-create"))
        self.assertContains(response, f'href="{self.url}">Cancel</a>', html=False)
