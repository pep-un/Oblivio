from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from oblivio.models import Match, Profile


def create_owner(username, display_name):
    user = get_user_model().objects.create_user(username=username)
    return user, Profile.objects.create(owner=user, display_name=display_name)


def editor_payload(form):
    """Submit the actual bound field names and values of an unmodified editor."""
    forms = [form, form.rows.management_form, *form.rows]
    return {
        field.html_name: field.value()
        for item in forms for field in item
        if field.value() is not None and field.value() is not False
    }


def route(name, pk=None):
    return reverse(f"oblivio:{name}", args=() if pk is None else (pk,))


class PageTests(TestCase):
    def assertShows(self, response, *fragments):
        for fragment in fragments:
            self.assertContains(response, fragment)

    def assertHides(self, response, *fragments):
        for fragment in fragments:
            self.assertNotContains(response, fragment)


def reviewed(resource, attribute, *, positive=True, removed=False, notes=""):
    status = Match.ValidationStatus
    now = timezone.now()
    return resource.matches.create(
        attribute=attribute, notes=notes, validation_at=now, resolved_at=now if removed else None,
        validation_status=status.CONFIRMED_POSITIVE if positive else status.CONFIRMED_NEGATIVE,
    )


class InventoryTests(PageTests):
    @classmethod
    def setUpTestData(cls):
        cls.user, cls.profile = create_owner("owner", "Owner")
        cls.other, cls.foreign = create_owner("other", "Other")
        cls.foreign_attribute = cls.foreign.attributes.create(kind="alias", value="Foreign private value")
        cls.foreign_resource = cls.foreign.resources.create(url="https://foreign.example/")
        cls.foreign_match = reviewed(cls.foreign_resource, cls.foreign_attribute, notes="Foreign note")

    def setUp(self):
        self.client.force_login(self.user)
