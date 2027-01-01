"""Integrated HTTP workflow and access checks for the 0.1 release gate."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from oblivio.models import Match, Profile, ProfileAttribute, Resource


class ReleaseWorkflowTests(TestCase):
    password = "synthetic-release-passphrase-42"

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.alice = User.objects.create_user(username="release-alice", password=cls.password)
        cls.bob = User.objects.create_user(username="release-bob", password=cls.password)

    def route(self, name, pk=None):
        return reverse(f"oblivio:{name}", args=[] if pk is None else [pk])

    def post(self, client, url, data):
        return client.post(
            url, {**data, "csrfmiddlewaretoken": client.cookies["csrftoken"].value},
            HTTP_ORIGIN="http://testserver",
        )

    def sign_in(self, user):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("login"))
        self.assertRedirects(
            self.post(client, reverse("login"), {"username": user.username, "password": self.password}),
            self.route("match-list"),
        )
        return client

    def test_complete_offline_exposure_workflow(self):
        # Use the actual authenticated views and submitted form fields, not services.
        with (
            patch("socket.getaddrinfo", side_effect=AssertionError("network forbidden")),
            patch("socket.socket.connect", side_effect=AssertionError("network forbidden")),
            patch("socket.socket.connect_ex", side_effect=AssertionError("network forbidden")),
        ):
            client = self.sign_in(self.alice)
            profile_url = self.route("profile")
            self.assertContains(client.get(profile_url), "Create your profile")
            self.assertRedirects(self.post(client, profile_url, {"display_name": "Synthetic profile"}), profile_url)
            self.assertRedirects(self.post(client, self.route("profile-edit"), {"display_name": "Reviewed profile"}), profile_url)
            profile = Profile.objects.get(owner=self.alice)
            self.assertEqual(profile.display_name, "Reviewed profile")

            for kind, value in (("email", "synthetic@example.invalid"), ("alias", "<b>Synthetic alias</b>"),
                                ("phone", "0100000000")):
                self.assertRedirects(self.post(client, self.route("attribute-create"), {
                    "kind": kind, "value": value, "active": "on",
                }), profile_url)

            attributes = list(profile.attributes.order_by("pk"))
            create = self.route("match-create")
            inventory = self.route("match-list")
            data = {
                "url": "https://EXPOSURE.example:443/demo#fragment",
                "attributes": [a.pk for a in attributes], "notes": "<script>synthetic note</script>",
            }
            self.assertRedirects(self.post(client, create, data), inventory)
            self.assertRedirects(self.post(client, create, data), inventory)
            resource = profile.resources.get()
            self.assertEqual(resource.url, "https://exposure.example/demo")
            matches = list(resource.matches.order_by("pk"))
            self.assertEqual(len(matches), 3)
            self.assertTrue(all(m.validation_status == Match.ValidationStatus.DISCOVERED for m in matches))
            positive, negative, discovered = matches
            self.assertNotContains(client.get(inventory), "synthetic@example.invalid")
            self.assertNotContains(client.get(inventory), "synthetic note")

            edit = self.route("resource-edit", resource.pk)
            editor = client.get(edit)
            self.assertEqual(editor.status_code, 200)
            formset = editor.context["match_formset"]
            payload = {
                "url": resource.url, "attributes": [a.pk for a in attributes],
                "revision": editor.context["form"].initial["revision"],
                "matches-TOTAL_FORMS": formset.total_form_count(),
                "matches-INITIAL_FORMS": formset.initial_form_count(),
                "bulk-status": Match.ValidationStatus.CONFIRMED_POSITIVE,
            }
            for i, match in enumerate(matches):
                payload.update({
                    f"matches-{i}-match_id": match.pk,
                    f"matches-{i}-validation_status": (
                        Match.ValidationStatus.CONFIRMED_NEGATIVE if match == negative
                        else Match.ValidationStatus.DISCOVERED
                    ),
                    f"matches-{i}-notes": match.notes,
                })
            payload["matches-0-bulk_selected"] = "on"
            self.assertRedirects(self.post(client, edit, payload), edit)
            positive.refresh_from_db()
            negative.refresh_from_db()
            discovered.refresh_from_db()
            self.assertEqual(positive.validation_status, Match.ValidationStatus.CONFIRMED_POSITIVE)
            self.assertEqual(negative.validation_status, Match.ValidationStatus.CONFIRMED_NEGATIVE)
            self.assertEqual(discovered.validation_status, Match.ValidationStatus.DISCOVERED)
            self.assertIsNone(negative.resolved_at)
            reviewed_at = positive.validation_at
            self.assertIsNotNone(reviewed_at)

            detail = self.route("match-detail", positive.pk)
            detail_page = client.get(detail)
            self.assertContains(detail_page, "synthetic@example.invalid")
            self.assertContains(detail_page, "&lt;script&gt;synthetic note&lt;/script&gt;")
            self.assertNotContains(detail_page, "<script>synthetic note</script>")

            resolution = self.route("match-resolution", positive.pk)
            for action, note in (("remove", "Removed manually"), ("reopen", "Reopened manually"),
                                 ("remove", "Removed again")):
                confirmation = client.get(resolution)
                self.assertEqual(confirmation.status_code, 200)
                self.assertRedirects(self.post(client, resolution, {
                    "revision": confirmation.context["form"].initial["revision"],
                    "action": action, "note": note,
                }), detail)
                positive.refresh_from_db()
                self.assertEqual(positive.validation_at, reviewed_at)
                self.assertEqual(positive.resolved_at is not None, action == "remove")
                self.assertIn(note, positive.notes)
            self.assertIn("Removed manually", positive.notes)
            self.assertIn("Reopened manually", positive.notes)

            filtered = client.get(inventory, {
                "url": "DEMO", "site": "EXPOSURE", "kind": "email",
                "validation_status": Match.ValidationStatus.CONFIRMED_POSITIVE, "removal": "removed",
            })
            self.assertEqual([row.record.pk for row in filtered.context["table"].paginated_rows], [positive.pk])
            self.assertContains(filtered, '5<span class="visually-hidden"> active filters')

            delete = self.route("match-delete", discovered.pk)
            confirmation = client.get(delete)
            self.assertTrue(Match.objects.filter(pk=discovered.pk).exists())
            self.assertRedirects(self.post(client, delete, {
                "revision": confirmation.context["form"].initial["revision"],
            }), inventory)
            self.assertEqual(set(resource.matches.values_list("pk", flat=True)), {positive.pk, negative.pk})
            self.assertEqual(profile.attributes.count(), 3)
            self.assertContains(client.get("/cases/"), "Create case")
            self.assertRedirects(self.post(client, reverse("logout"), {}), reverse("login"))
            self.assertRedirects(client.get(inventory), reverse("login") + "?next=" + inventory)

    def test_two_account_access_matrix_and_csrf(self):
        clients = {}
        records = {}
        for user in (self.alice, self.bob):
            clients[user.pk] = self.sign_in(user)
            profile = Profile.objects.create(owner=user, display_name=f"{user.username} profile")
            attribute = ProfileAttribute.objects.create(profile=profile, kind="alias", value=f"{user.username} private")
            resource = Resource.objects.create(profile=profile, url=f"https://{user.username}.example/")
            match = Match.objects.create(
                resource=resource, attribute=attribute, notes=f"{user.username} private note",
                validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE, validation_at=timezone.now(),
            )
            records[user.pk] = (profile, attribute, resource, match)

        for user, other in ((self.alice, self.bob), (self.bob, self.alice)):
            client = clients[user.pk]
            profile, attribute, resource, match = records[user.pk]
            foreign_profile, foreign_attribute, foreign_resource, foreign_match = records[other.pk]
            self.assertNotContains(client.get(self.route("profile")), foreign_attribute.value)
            inventory = client.get(self.route("match-list"), {"profile": foreign_profile.pk, "owner": other.pk})
            self.assertContains(inventory, resource.url)
            self.assertNotContains(inventory, foreign_resource.url)
            self.assertNotContains(inventory, attribute.value)

            for name, own, foreign in (
                ("attribute-edit", attribute, foreign_attribute), ("attribute-delete", attribute, foreign_attribute),
                ("match-detail", match, foreign_match), ("match-edit", match, foreign_match),
                ("resource-edit", resource, foreign_resource), ("match-resolution", match, foreign_match),
                ("match-delete", match, foreign_match),
            ):
                with self.subTest(user=user.username, route=name):
                    own_url = self.route(name, own.pk)
                    foreign_url = self.route(name, foreign.pk)
                    self.assertEqual(client.get(own_url).status_code, 302 if name == "match-edit" else 200)
                    self.assertEqual(client.get(foreign_url).status_code, 404)
                    expected = 405 if name in ("match-detail", "match-edit") else 404
                    self.assertEqual(self.post(client, foreign_url, {"note": "Forbidden"}).status_code, expected)

            for url in [
                self.route("profile"), self.route("profile-edit"), self.route("profile-delete"),
                self.route("attribute-create"), self.route("attribute-edit", attribute.pk),
                self.route("attribute-delete", attribute.pk), self.route("match-create"),
                self.route("resource-edit", resource.pk), self.route("match-resolution", match.pk),
                self.route("match-delete", match.pk), reverse("logout"),
            ]:
                with self.subTest(user=user.username, csrf=url):
                    self.assertEqual(client.post(url, {}).status_code, 403)

            forbidden = self.post(client, self.route("match-create"), {
                "url": "https://forged.example/", "attributes": [foreign_attribute.pk],
            })
            self.assertEqual(forbidden.status_code, 200)
            self.assertTrue(forbidden.context["form"].errors)
            self.assertFalse(Resource.objects.filter(url="https://forged.example/").exists())
            self.assertEqual(client.get(reverse("admin:index")).status_code, 302)

        for profile, attribute, resource, match in records.values():
            self.assertTrue(Profile.objects.filter(pk=profile.pk).exists())
            self.assertTrue(ProfileAttribute.objects.filter(pk=attribute.pk).exists())
            match.refresh_from_db()
            self.assertEqual(match.resource_id, resource.pk)
            self.assertIsNone(match.resolved_at)
            self.assertEqual(match.notes, f"{profile.owner.username} private note")
