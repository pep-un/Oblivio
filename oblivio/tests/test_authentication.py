from django.contrib.auth import SESSION_KEY, get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from .helpers import PageTests, route, create_owner

User = get_user_model()


class AuthenticationTests(PageTests):
    @classmethod
    def setUpTestData(cls):
        cls.credentials = {"username": "alice-test", "password": "synthetic-alice-password"}
        cls.alice = User.objects.create_user(**cls.credentials)
        cls.bob = User.objects.create_user(username="bob-test", password="synthetic-bob-password")
        cls.inactive = User.objects.create_user(
            username="inactive-test", password="synthetic-inactive-password", is_active=False
        )

    def test_anonymous_business_page_redirects_to_login(self):
        self.assertRedirects(self.client.get(route("foundation")), reverse("login") + "?next=/")

    def test_login_form_is_rendered(self):
        response = self.client.get(reverse("login"))
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "widgets/form.html")
        self.assertContains(response, '<title>Log in | Oblivio</title>', html=True)
        self.assertShows(response, 'name="username"', 'name="password"', 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'class="col-sm-4 col-form-label"', count=2)
        self.assertContains(response, 'class="form-control"', count=2)

    def test_valid_credentials_authenticate_only_the_account(self):
        response = self.client.post(reverse("login"), self.credentials)
        self.assertRedirects(response, route("match-list"))
        self.assertEqual(self.client.session[SESSION_KEY], str(self.alice.pk))
        response = self.client.get(route("foundation"), follow=True)
        self.assertContains(response, self.alice.username)
        self.assertHides(response, self.bob.username, reverse("admin:index"))

    def test_user_navigation_contains_profile_and_post_logout_menu(self):
        self.client.force_login(self.alice)
        response = self.client.get(route("foundation"), follow=True)
        body = response.content.decode()
        menu = body.split('<details ', 1)[1].split('</details>', 1)[0]
        for fragment in (
            self.alice.username, "rounded-circle", 'class="bi bi-chevron-down flex-shrink-0"',
            'aria-hidden="true"></span>', f'href="{route("profile")}"',
            f'method="post" action="{reverse("logout")}"', 'name="csrfmiddlewaretoken"',
        ):
            self.assertIn(fragment, menu)
        for fragment in (".svg", 'summary class="btn', reverse("admin:index")):
            self.assertNotIn(fragment, menu)

    def test_invalid_or_inactive_credentials_do_not_authenticate(self):
        for username, password in (
            (self.alice.username, "incorrect"),
            (self.inactive.username, "synthetic-inactive-password"),
            ("unknown-test", "incorrect"),
        ):
            with self.subTest(username=username):
                response = self.client.post(reverse("login"), {"username": username, "password": password})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
                self.assertNotIn(SESSION_KEY, self.client.session)

    def test_external_next_is_not_trusted(self):
        data = self.credentials | {"next": "https://example.invalid/elsewhere"}
        response = self.client.post(reverse("login"), data)
        self.assertRedirects(response, route("match-list"))

    def test_logout_requires_post_and_ends_the_session(self):
        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertNotIn(SESSION_KEY, self.client.session)
        self.assertRedirects(self.client.get(route("foundation")), reverse("login") + "?next=/")

    def test_login_and_logout_enforce_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.get(reverse("login"))
        for action, data in (("login", self.credentials), ("logout", {})):
            url = reverse(action)
            self.assertEqual(client.post(url, data).status_code, 403)
            token = client.cookies["csrftoken"].value
            self.assertEqual(client.post(url, data | {"csrfmiddlewaretoken": token}).status_code, 302)
            self.assertEqual(SESSION_KEY in client.session, action == "login")

    def test_browser_form_origins_are_checked_without_nulling_same_origin(self):
        client = Client(enforce_csrf_checks=True)
        response = client.get(reverse("login"))
        self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
        credentials = self.credentials | {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        for origin in ("null", "https://example.invalid"):
            with self.subTest(origin=origin):
                self.assertEqual(client.post(reverse("login"), credentials, HTTP_ORIGIN=origin).status_code, 403)
                self.assertNotIn(SESSION_KEY, client.session)

        client.defaults["HTTP_ORIGIN"] = "http://testserver"
        self.assertRedirects(client.post(reverse("login"), credentials), route("match-list"))
        self.assertIn(SESSION_KEY, client.session)
        token = client.cookies["csrftoken"].value
        self.assertRedirects(client.post(reverse("logout"), {"csrfmiddlewaretoken": token}), reverse("login"))
        self.assertNotIn(SESSION_KEY, client.session)

    def test_no_public_registration_or_password_reset_route(self):
        for url in ("/accounts/register/", "/accounts/signup/", "/accounts/password_reset/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)


class AdministrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(
            username="admin-test", password="synthetic-admin-password", email="admin@example.invalid"
        )
        cls.ordinary = User.objects.create_user(username="ordinary-test", password="synthetic-user-password")

    def test_ordinary_user_cannot_access_admin_urls(self):
        self.client.force_login(self.ordinary)
        for url in (
            reverse("admin:index"),
            reverse("admin:oblivio_user_add"),
            reverse("admin:oblivio_user_change", args=[self.admin.pk]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("admin:login") + "?next="))
        response = self.client.post(
            reverse("admin:oblivio_user_change", args=[self.admin.pk]),
            {"username": "tampered-test"},
        )
        self.assertEqual(response.status_code, 302)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.username, "admin-test")

    def test_trusted_admin_provisions_ordinary_user_with_native_admin(self):
        self.client.force_login(self.admin)
        url = reverse("admin:oblivio_user_add")
        self.assertEqual(self.client.get(url).status_code, 200)
        password = "synthetic-mountain-orbit-42"
        response = self.client.post(url, {
            "username": "provisioned-test", "usable_password": "true", "password1": password, "password2": password,
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="provisioned-test")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.check_password(password))
        self.client.logout()
        data = {"username": user.username, "password": password}
        self.assertRedirects(self.client.post(reverse("login"), data), route("match-list"))


class OwnerScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice, alice_profile = create_owner("scope-alice", "Alice")
        cls.bob, bob_profile = create_owner("scope-bob", "Bob")
        cls.first = alice_profile.attributes.create(kind="alias", value="Alice")
        cls.second = bob_profile.attributes.create(kind="alias", value="Bob")

    def edit_url(self, attribute):
        return route("attribute-edit", attribute.pk)

    def test_each_user_can_access_only_their_own_object(self):
        for user, own, other in ((self.alice, self.first, self.second), (self.bob, self.second, self.first)):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertContains(self.client.get(self.edit_url(own)), own.value)
                self.assertEqual(self.client.get(self.edit_url(other)).status_code, 404)

    def test_forged_target_cannot_mutate_another_account(self):
        self.client.force_login(self.alice)
        payload = {"kind": "alias", "value": "Updated", "profile": self.second.profile_id}
        self.assertEqual(self.client.post(self.edit_url(self.second), payload).status_code, 404)
        self.assertRedirects(self.client.post(self.edit_url(self.first), payload), route("profile"))
        self.first.refresh_from_db()
        self.second.refresh_from_db()
        self.assertEqual(self.first.value, "Updated")
        self.assertEqual(self.first.profile.owner, self.alice)
        self.assertEqual(self.second.value, "Bob")

    def test_anonymous_access_to_scoped_view_is_redirected(self):
        url = route("attribute-edit", self.first.pk)
        self.assertRedirects(self.client.get(url), reverse("login") + "?next=" + url)

    def test_missing_profile_fails_closed(self):
        self.client.force_login(User.objects.create_user(username="no-profile"))
        self.assertEqual(self.client.get(self.edit_url(self.first)).status_code, 404)
        self.assertEqual(self.client.post(self.edit_url(self.first), {"value": "Changed"}).status_code, 404)
