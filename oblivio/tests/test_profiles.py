from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from oblivio.filters import ProfileAttributeFilter
from oblivio.models import Profile, ProfileAttribute
from oblivio.tables import ProfileAttributeTable

User = get_user_model()


class ProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username="alice-profile", email="alice@example.invalid")
        cls.bob = User.objects.create_user(username="bob-profile")
        cls.bob_profile = Profile.objects.create(owner=cls.bob, display_name="Other person")
        ProfileAttribute.objects.create(
            profile=cls.bob_profile, kind=ProfileAttribute.Kind.EMAIL, value="other@example.invalid"
        )

    def setUp(self):
        self.client.force_login(self.alice)

    def test_onboarding_does_not_create_on_get_or_copy_login_email(self):
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, "Create your profile")
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "widgets/form.html")
        self.assertFalse(Profile.objects.filter(owner=self.alice).exists())
        self.assertNotContains(response, self.alice.email)
        self.assertRedirects(
            self.client.post(reverse("oblivio:profile"), {"display_name": "My profile"}),
            reverse("oblivio:profile"),
        )
        profile = Profile.objects.get(owner=self.alice)
        self.assertEqual(profile.display_name, "My profile")
        self.assertFalse(profile.attributes.exists())

    def test_server_sets_owner_and_edit_uses_separate_route(self):
        url = reverse("oblivio:profile")
        self.assertRedirects(
            self.client.post(url, {"display_name": "My profile", "owner": self.bob.pk}), url
        )
        self.assertEqual(self.client.post(url, {"display_name": "Unexpected"}).status_code, 405)
        self.assertEqual(Profile.objects.get(owner=self.alice).display_name, "My profile")
        self.assertRedirects(
            self.client.post(reverse("oblivio:profile-edit"), {
                "display_name": "Updated", "owner": self.bob.pk, "profile": self.bob_profile.pk,
            }),
            url,
        )
        self.assertEqual(Profile.objects.filter(owner=self.alice).count(), 1)
        self.assertEqual(Profile.objects.get(owner=self.alice).display_name, "Updated")
        self.bob_profile.refresh_from_db()
        self.assertEqual(self.bob_profile.display_name, "Other person")

    def test_existing_profile_is_read_only_with_separate_edit_form(self):
        Profile.objects.create(owner=self.alice, display_name="My profile")
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, '<h1 class="h3 mb-3 text-break">Profile My profile</h1>', html=True)
        self.assertNotContains(response, 'name="display_name"')
        self.assertContains(response, reverse("oblivio:profile-edit"))
        self.assertContains(response, f"""
            <div class="d-flex flex-wrap gap-2 mt-2">
                <a class="btn btn-outline-secondary oblivio-action" href="{reverse("oblivio:profile-edit")}">
                    <span class="bi bi-pencil" aria-hidden="true"></span> Edit profile
                </a>
                <a class="btn btn-outline-danger oblivio-action" href="{reverse("oblivio:profile-delete")}">
                    <span class="bi bi-trash" aria-hidden="true"></span> Delete profile
                </a>
            </div>
        """, html=True)
        edit = self.client.get(reverse("oblivio:profile-edit"))
        self.assertContains(edit, 'name="display_name"')
        self.assertNotContains(edit, "<table")
        self.assertContains(edit, "My profile")

    def test_edit_requires_existing_profile_and_valid_name(self):
        url = reverse("oblivio:profile-edit")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"display_name": "New"}).status_code, 404)
        profile = Profile.objects.create(owner=self.alice, display_name="My profile")
        response = self.client.post(url, {"display_name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertIn("display_name", response.context["form"].errors)
        profile.refresh_from_db()
        self.assertEqual(profile.display_name, "My profile")

    def test_edit_enforces_csrf(self):
        Profile.objects.create(owner=self.alice, display_name="My profile")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alice)
        url = reverse("oblivio:profile-edit")
        self.assertEqual(client.post(url, {"display_name": "Changed"}).status_code, 403)
        client.get(url)
        self.assertRedirects(client.post(url, {
            "display_name": "Changed", "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
        }), reverse("oblivio:profile"))
        self.assertEqual(Profile.objects.get(owner=self.alice).display_name, "Changed")

    def test_invalid_display_name_does_not_create_profile(self):
        response = self.client.post(reverse("oblivio:profile"), {"display_name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertFalse(Profile.objects.filter(owner=self.alice).exists())

    def test_profile_page_does_not_show_foreign_data(self):
        Profile.objects.create(owner=self.alice, display_name="My profile")
        response = self.client.get(reverse("oblivio:profile") + f"?profile={self.bob_profile.pk}")
        self.assertContains(response, "My profile")
        self.assertNotContains(response, "Other person")
        self.assertNotContains(response, "other@example.invalid")

    def test_main_content_is_selected_by_the_view_not_query_parameters(self):
        Profile.objects.create(owner=self.alice, display_name="My profile")
        response = self.client.get(reverse("oblivio:profile"), {
            "content_template": "widgets/form.html",
            "page_title": "Forged title",
            "page_heading": "Forged heading",
        })
        self.assertTemplateUsed(response, "main.html")
        self.assertTemplateUsed(response, "pages/profile.html")
        self.assertTemplateUsed(response, "widgets/filters.html")
        self.assertTemplateUsed(response, "widgets/table.html")
        self.assertTemplateNotUsed(response, "widgets/form.html")
        self.assertContains(response, "<title>Profile | Oblivio</title>", html=True)
        self.assertNotContains(response, "Forged title")
        self.assertNotContains(response, "Forged heading")

    def test_shared_delete_confirmation_escapes_record_values(self):
        unsafe = "<script>alert(1)</script>"
        profile = Profile.objects.create(owner=self.alice, display_name=unsafe)
        attribute = ProfileAttribute.objects.create(profile=profile, kind="other", value=unsafe)
        for url in (
            reverse("oblivio:profile-delete"),
            reverse("oblivio:attribute-delete", args=[attribute.pk]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertTemplateUsed(response, "main.html")
                self.assertTemplateUsed(response, "widgets/form.html")
                self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
                self.assertNotContains(response, unsafe)
                self.assertContains(response, 'class="btn btn-danger oblivio-action"')
                self.assertContains(response, 'name="csrfmiddlewaretoken"')

    def test_multiple_profiles_are_allowed_in_database_but_ui_fails_closed(self):
        Profile.objects.create(owner=self.alice, display_name="First")
        Profile.objects.create(owner=self.alice, display_name="Second")
        self.assertEqual(Profile.objects.filter(owner=self.alice).count(), 2)
        for method, url in (
            ("get", reverse("oblivio:profile")),
            ("post", reverse("oblivio:profile")),
            ("get", reverse("oblivio:profile-edit")),
            ("post", reverse("oblivio:profile-edit")),
            ("get", reverse("oblivio:attribute-create")),
            ("post", reverse("oblivio:profile-delete")),
        ):
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(response.status_code, 404)
        self.assertEqual(Profile.objects.filter(owner=self.alice).count(), 2)

    def test_profile_delete_requires_post_and_removes_only_own_attributes(self):
        profile = Profile.objects.create(owner=self.alice, display_name="My profile")
        ProfileAttribute.objects.create(profile=profile, kind="city", value="Synthetic City")
        url = reverse("oblivio:profile-delete")
        self.assertContains(self.client.get(url), "all its personal information")
        self.assertTrue(Profile.objects.filter(pk=profile.pk).exists())
        self.assertEqual(self.client.delete(url).status_code, 405)
        self.assertRedirects(
            self.client.post(url, {"profile": self.bob_profile.pk}),
            reverse("oblivio:profile"),
        )
        self.assertFalse(Profile.objects.filter(pk=profile.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.alice.pk).exists())
        self.assertFalse(ProfileAttribute.objects.filter(profile_id=profile.pk).exists())
        self.assertTrue(Profile.objects.filter(pk=self.bob_profile.pk).exists())

    def test_anonymous_profile_and_attribute_access_redirects(self):
        self.client.logout()
        for url in (reverse("oblivio:profile"), reverse("oblivio:profile-edit"), reverse("oblivio:profile-delete"),
                    reverse("oblivio:attribute-create")):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), reverse("login") + "?next=" + url)

    def test_attribute_creation_requires_a_profile(self):
        url = reverse("oblivio:attribute-create")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"kind": "city", "value": "Synthetic"}).status_code, 404)


class AttributeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = User.objects.create_user(username="attribute-alice")
        cls.bob = User.objects.create_user(username="attribute-bob")
        cls.profile = Profile.objects.create(owner=cls.alice, display_name="My profile")
        cls.other_profile = Profile.objects.create(owner=cls.bob, display_name="Other profile")
        cls.foreign = ProfileAttribute.objects.create(
            profile=cls.other_profile, kind="email", value="foreign@example.invalid"
        )
        cls.own = ProfileAttribute.objects.create(profile=cls.profile, kind="city", value="Synthetic City")

    def setUp(self):
        self.client.force_login(self.alice)

    def create(self, **overrides):
        data = {"kind": "email", "value": "first@example.invalid", "active": "on"}
        data.update(overrides)
        return self.client.post(reverse("oblivio:attribute-create"), data)

    def test_create_distinct_values_same_type_and_ignore_forged_profile(self):
        self.assertRedirects(self.create(profile=self.other_profile.pk), reverse("oblivio:profile"))
        self.assertRedirects(self.create(value="second@example.invalid"), reverse("oblivio:profile"))
        self.assertEqual(self.profile.attributes.filter(kind="email").count(), 2)
        self.assertEqual(self.other_profile.attributes.count(), 1)

    def test_normalized_duplicate_is_rejected_but_different_kind_is_allowed(self):
        self.assertRedirects(self.create(kind="alias", value="Ａlïce   Test"), reverse("oblivio:profile"))
        response = self.create(kind="alias", value="ALÏCE test")
        self.assertEqual(response.status_code, 200)
        self.assertIn("value", response.context["form"].errors)
        self.assertRedirects(self.create(kind="full_name", value="ALÏCE test"), reverse("oblivio:profile"))
        self.assertEqual(self.profile.attributes.get(kind="alias").value, "Ａlïce   Test")

    def test_empty_value_invalid_kind_and_duplicate_are_rejected(self):
        for data in (
            {"value": "   "}, {"kind": "unsupported"}, {"kind": "city", "value": "Synthetic City"},
        ):
            with self.subTest(data=data):
                response = self.create(**data)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(self.profile.attributes.count(), 1)

    def test_update_can_deactivate_and_reactivate_own_attribute(self):
        url = reverse("oblivio:attribute-edit", args=[self.own.pk])
        self.assertContains(self.client.get(url), self.own.value)
        self.assertRedirects(self.client.post(url, {
            "kind": "city", "value": "New City",
            "profile": self.other_profile.pk,
        }), reverse("oblivio:profile"))
        self.own.refresh_from_db()
        self.assertFalse(self.own.active)
        self.assertEqual(self.own.profile, self.profile)
        self.assertEqual(self.own.value, "New City")
        self.assertNotIn(self.own, ProfileAttribute.objects.active_for_profile(self.profile))
        response = self.client.post(url, {
            "kind": "city", "value": "New City", "active": "on",
        })
        self.assertRedirects(response, reverse("oblivio:profile"))
        self.assertIn(self.own, ProfileAttribute.objects.active_for_profile(self.profile))

    def test_editing_to_another_normalized_attribute_rejected(self):
        other = ProfileAttribute.objects.create(profile=self.profile, kind="city", value="Other City")
        response = self.client.post(reverse("oblivio:attribute-edit", args=[other.pk]), {
            "kind": "city", "value": "synthetic  city", "active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("value", response.context["form"].errors)
        other.refresh_from_db()
        self.assertEqual(other.value, "Other City")

    def test_active_selection_excludes_inactive_and_foreign(self):
        ProfileAttribute.objects.create(profile=self.profile, kind="alias", value="Old alias", active=False)
        self.assertEqual(list(ProfileAttribute.objects.active_for_profile(self.profile)), [self.own])

    def test_foreign_object_access_denied_on_get_and_post(self):
        for route in ("oblivio:attribute-edit", "oblivio:attribute-delete"):
            url = reverse(route, args=[self.foreign.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {"kind": "email", "value": "changed"}).status_code, 404)
        self.foreign.refresh_from_db()
        self.assertEqual(self.foreign.value, "foreign@example.invalid")

    def test_delete_own_attribute_requires_confirmation_and_post(self):
        url = reverse("oblivio:attribute-delete", args=[self.own.pk])
        self.assertContains(self.client.get(url), self.own.value)
        self.assertTrue(ProfileAttribute.objects.filter(pk=self.own.pk).exists())
        self.assertRedirects(self.client.post(url), reverse("oblivio:profile"))
        self.assertFalse(ProfileAttribute.objects.filter(pk=self.own.pk).exists())
        self.assertTrue(ProfileAttribute.objects.filter(pk=self.foreign.pk).exists())

    def test_profile_attribute_forms_enforce_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.alice)
        url = reverse("oblivio:attribute-create")
        self.assertEqual(client.post(url, {"kind": "alias", "value": "New"}).status_code, 403)
        self.assertEqual(client.post(reverse("oblivio:attribute-delete", args=[self.own.pk])).status_code, 403)
        self.assertTrue(ProfileAttribute.objects.filter(pk=self.own.pk).exists())

    def test_rendered_attribute_values_are_escaped(self):
        self.assertRedirects(self.create(kind="other", value="<script>alert(1)</script>"), reverse("oblivio:profile"))
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_profile_attributes_are_rendered_in_a_compact_table(self):
        ProfileAttribute.objects.create(
            profile=self.profile, kind="city", value="Former City", active=False
        )
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, '<table class="table table-sm table-hover align-middle">')
        self.assertContains(response, '<th scope="col">Type</th>', html=True)
        self.assertContains(response, self.own.value)
        self.assertContains(response, "Former City")
        self.assertContains(response, '<span class="text-secondary">Inactive</span>', html=True)
        self.assertContains(response, reverse("oblivio:attribute-edit", args=[self.own.pk]))
        self.assertContains(response, reverse("oblivio:attribute-delete", args=[self.own.pk]))
        self.assertNotContains(response, self.foreign.value)
        self.assertContains(response, 'aria-label="Edit City"')
        self.assertContains(response, 'aria-label="Delete City"')
        self.assertNotContains(response, "Personal information")
        self.assertContains(response, 'class="btn-group btn-group-sm"', count=2)
        self.assertNotContains(response, " btn-sm")
        self.assertContains(response, 'class="btn btn-outline-primary oblivio-action ms-auto"')
        self.assertContains(response, 'class="btn btn-outline-danger oblivio-action"')
        for icon in ("pencil", "trash", "plus-lg"):
            self.assertContains(response, f'class="bi bi-{icon}" aria-hidden="true"')
        self.assertNotContains(response, "oblivio-icon")
        self.assertNotContains(response, ".svg")
        self.assertContains(response, "/static/oblivio.css")

    def test_filter_and_add_attribute_share_an_aligned_toolbar_above_table(self):
        for params in ({}, {"kind": "city", "active": "true"}):
            with self.subTest(params=params):
                response = self.client.get(reverse("oblivio:profile"), params)
                body = response.content.decode()
                start = body.index(
                    '<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">'
                )
                end = body.index('<table ', start)
                toolbar = body[start:end]
                self.assertIn('<details class="dropdown filter-dropdown d-inline-block">', toolbar)
                self.assertRegex(
                    toolbar,
                    r'</details>\s*<a class="btn btn-outline-primary oblivio-action ms-auto"'
                    r' href="[^"]+">.*?Add attribute</a>\s*</div>',
                )
                self.assertLess(body.index('<h1 class="h3 mb-3 text-break">'), start)
                self.assertGreater(body.index('> Edit profile</a>'), end)
                self.assertGreater(body.index('> Delete profile</a>'), end)

    def test_profile_table_orders_by_type_active_then_case_insensitive_value(self):
        for kind, active, value in (
            ("email", False, "alpha@example.invalid"),
            ("email", True, "Zulu@example.invalid"),
            ("email", True, "beta@example.invalid"),
            ("city", False, "A City"),
            ("city", True, "Z City"),
            ("city", True, "another City"),
            ("alias", False, "Alias value"),
            ("address", True, "Address value"),
        ):
            ProfileAttribute.objects.create(
                profile=self.profile, kind=kind, active=active, value=value,
            )
        response = self.client.get(reverse("oblivio:profile"))
        expected = [
            "Alias value", "another City", "Synthetic City", "Z City", "A City",
            "beta@example.invalid", "Zulu@example.invalid", "alpha@example.invalid", "Address value",
        ]
        table = response.context["attributes_table"]
        self.assertIsInstance(table, ProfileAttributeTable)
        self.assertEqual([row.record.value for row in table.rows], expected)
        body = response.content.decode()
        positions = [body.index(f'<td class="text-break">{value}</td>') for value in expected]
        self.assertEqual(positions, sorted(positions))
        self.assertNotContains(response, self.foreign.value)

    def test_profile_filters_are_composable_and_owner_scoped(self):
        inactive_city = ProfileAttribute.objects.create(
            profile=self.profile, kind="city", value="Former City", active=False
        )
        email = ProfileAttribute.objects.create(
            profile=self.profile, kind="email", value="active@example.invalid"
        )
        url = reverse("oblivio:profile")
        for filters, expected in (
            ({"kind": "city"}, [self.own, inactive_city]),
            ({"active": "false"}, [inactive_city]),
            ({"active": "true"}, [self.own, email]),
            ({"kind": "city", "active": "false"}, [inactive_city]),
            ({"kind": "", "active": ""}, [self.own, inactive_city, email]),
        ):
            with self.subTest(filters=filters):
                response = self.client.get(url, {**filters, "profile": self.other_profile.pk})
                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response.context["attribute_filter"], ProfileAttributeFilter)
                self.assertEqual(
                    [row.record for row in response.context["attributes_table"].rows],
                    expected,
                )
                for attribute in expected:
                    self.assertContains(response, attribute.value)
                self.assertNotContains(response, self.foreign.value)
                self.assertNotContains(
                    response, reverse("oblivio:attribute-edit", args=[self.foreign.pk])
                )

    def test_filter_no_matches_and_invalid_choices(self):
        url = reverse("oblivio:profile")
        for params in ({"kind": "alias"}, {"kind": "invalid"}, {"active": "invalid"}):
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "No attributes match these filters.")
                self.assertNotContains(response, self.own.value)
                self.assertNotContains(response, self.foreign.value)
                self.assertEqual(len(response.context["attributes_table"].rows), 0)
                if "invalid" in params.values():
                    self.assertTrue(response.context["attribute_filter"].form.errors)
                    self.assertContains(response, "Select a valid choice.")

    def test_filter_dropdown_badge_counts_active_filters_and_clear_resets_it(self):
        url = reverse("oblivio:profile")
        for params, count in (
            ({}, 0),
            ({"kind": "city", "active": ""}, 1),
            ({"active": "false"}, 1),
            ({"kind": "city", "active": "true"}, 2),
            ({"kind": "", "active": ""}, 0),
        ):
            with self.subTest(params=params):
                response = self.client.get(url, params)
                self.assertContains(response, '<details class="dropdown filter-dropdown d-inline-block">')
                self.assertContains(response, '<summary class="btn btn-outline-secondary dropdown-toggle">')
                self.assertContains(response, 'class="dropdown-menu filter-panel shadow-sm p-3 mt-1"')
                self.assertContains(response, '>Apply</button>')
                self.assertContains(response, f'href="{url}">Clear</a>')
                if count:
                    noun = "filter" if count == 1 else "filters"
                    self.assertContains(
                        response,
                        f'<span class="badge rounded-pill text-bg-primary ms-1">{count}'
                        f'<span class="visually-hidden"> active {noun}</span></span>',
                        html=True,
                    )
                else:
                    self.assertNotContains(response, "text-bg-primary ms-1")

    def test_invalid_filter_opens_panel_without_counting_unapplied_filters(self):
        response = self.client.get(reverse("oblivio:profile"), {"kind": "city", "active": "invalid"})
        self.assertContains(response, '<details class="dropdown filter-dropdown d-inline-block" open>')
        self.assertContains(response, "Select a valid choice.")
        self.assertNotContains(response, "text-bg-primary ms-1")
        self.assertNotContains(response, self.own.value)

    def test_filter_form_uses_only_categorical_fields_without_remote_assets(self):
        response = self.client.get(reverse("oblivio:profile"))
        self.assertEqual(list(response.context["attribute_filter"].form.fields), ["kind", "active"])
        self.assertContains(response, 'aria-label="Filter attributes"')
        self.assertContains(response, 'name="kind"')
        self.assertContains(response, 'name="active"')
        self.assertNotContains(response, 'name="value"')
        self.assertNotContains(response, 'name="label"')
        self.assertNotContains(response, '<script')
        self.assertNotContains(response, "cdn.jsdelivr.net")

    def test_filter_parameters_do_not_change_fixed_order_or_paginate_profile(self):
        ProfileAttribute.objects.create(
            profile=self.profile, kind="alias", value="Synthetic Alias"
        )
        response = self.client.get(reverse("oblivio:profile"), {"sort": "-kind", "page": "9"})
        self.assertEqual(
            [row.record.value for row in response.context["attributes_table"].rows],
            ["Synthetic Alias", self.own.value],
        )
        self.assertNotContains(response, 'aria-label="Table navigation"')

    def test_attribute_forms_share_aligned_fields_and_button_order(self):
        for url in (reverse("oblivio:attribute-create"),
                    reverse("oblivio:attribute-edit", args=[self.own.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'class="col-sm-4 col-form-label"', count=4)
                for widget_class in ("form-control", "form-select", "form-check-input"):
                    self.assertContains(response, f'class="{widget_class}"')
                self.assertContains(response, 'class="btn btn-outline-secondary oblivio-action"')
                body = response.content.decode()
                self.assertContains(response, 'class="btn btn-primary oblivio-action"')
                self.assertContains(response, 'justify-content-end gap-2 mt-4')
                self.assertLess(body.index('>Cancel</a>'), body.index('>Save</button>'))

    def test_confirmation_forms_style_cancel_and_use_bootstrap_icon(self):
        for url in (reverse("oblivio:profile-delete"),
                    reverse("oblivio:attribute-delete", args=[self.own.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, 'class="btn btn-danger oblivio-action"')
                self.assertContains(response, 'class="bi bi-trash"')
                self.assertContains(response, 'class="btn btn-outline-secondary oblivio-action"')
                self.assertNotContains(response, 'class="btn btn-link"')
                self.assertContains(response, 'justify-content-end gap-2 mt-4')
                body = response.content.decode()
                self.assertLess(body.index('>Cancel</a>'), body.index('class="btn btn-danger oblivio-action"'))

    def test_optional_label_follows_value_with_contextual_help(self):
        response = self.client.get(reverse("oblivio:attribute-create"))
        form = response.context["form"]
        self.assertEqual(list(form.fields), ["kind", "value", "label", "active"])
        self.assertFalse(form.fields["label"].required)
        self.assertContains(response, "Label (optional)")
        self.assertContains(response, 'aria-label="Help for Label (optional)"')
        self.assertContains(response, 'id="id_label_helptext"')
        self.assertContains(response, 'aria-describedby="id_label_helptext"')
        self.assertContains(response, "Not used for matching.")
        self.assertLess(response.content.index(b'name="value"'), response.content.index(b'name="label"'))

    def test_label_is_optional_editable_and_displayed_in_type_column(self):
        self.assertRedirects(self.create(label="Work"), reverse("oblivio:profile"))
        attribute = self.profile.attributes.get(kind="email")
        self.assertEqual(attribute.label, "Work")
        self.assertEqual(self.own.label, "")
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, '<span class="badge rounded-pill bg-secondary-subtle text-secondary-emphasis text-wrap text-break mw-100">Work</span>', html=True)
        self.assertContains(response, 'rounded-pill bg-secondary-subtle', count=1)
        self.assertContains(response, '''
            <th scope="row" class="fw-normal">
                <span class="text-nowrap">Email</span>
                <span class="badge rounded-pill bg-secondary-subtle text-secondary-emphasis text-wrap text-break mw-100">Work</span>
            </th>
        ''', html=True)
        self.assertContains(response, '<td class="text-break">first@example.invalid</td>', html=True)
        url = reverse("oblivio:attribute-edit", args=[attribute.pk])
        self.assertRedirects(self.client.post(url, {
            "kind": "email", "value": attribute.value, "label": "", "active": "on",
        }), reverse("oblivio:profile"))
        attribute.refresh_from_db()
        self.assertEqual(attribute.label, "")
        self.assertNotContains(self.client.get(reverse("oblivio:profile")), "rounded-pill bg-secondary-subtle")

    def test_label_does_not_change_uniqueness_and_is_escaped(self):
        self.assertRedirects(self.create(label="<script>alert(1)</script>"), reverse("oblivio:profile"))
        response = self.client.get(reverse("oblivio:profile"))
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")
        duplicate = self.create(label="Another label", value="FIRST@example.invalid")
        self.assertIn("value", duplicate.context["form"].errors)
        self.assertEqual(self.profile.attributes.filter(kind="email").count(), 1)
        invalid = self.create(label="a" * 121, value="different@example.invalid")
        self.assertIn("label", invalid.context["form"].errors)

    def test_exact_duplicate_database_constraint(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProfileAttribute.objects.create(profile=self.profile, kind=self.own.kind, value=self.own.value, label="Alternate")

    def test_model_validation_rejects_equivalent_value(self):
        attribute = ProfileAttribute(profile=self.profile, kind="city", value="synthetic  CITY")
        with self.assertRaises(ValidationError):
            attribute.full_clean()


class ProfileAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username="profile-admin", password="synthetic-admin")
        cls.user = User.objects.create_user(username="profile-user")
        cls.other = User.objects.create_user(username="profile-other")
        cls.profile = Profile.objects.create(owner=cls.user, display_name="First profile")
        cls.attribute = ProfileAttribute.objects.create(profile=cls.profile, kind="alias", value="Alice")

    def test_trusted_admin_can_create_profile_once(self):
        self.client.force_login(self.admin)
        url = reverse("admin:oblivio_profile_add")
        response = self.client.post(url, {"owner": self.other.pk, "display_name": "New"})
        self.assertEqual(response.status_code, 302)
        response = self.client.post(url, {"owner": self.other.pk, "display_name": "Duplicate"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("owner", response.context["adminform"].form.errors)
        self.assertEqual(Profile.objects.filter(owner=self.other).count(), 1)

    def test_admin_cannot_reassign_existing_owner_or_attribute_profile(self):
        self.client.force_login(self.admin)
        other_profile = Profile.objects.create(owner=self.other, display_name="Other")
        response = self.client.post(reverse("admin:oblivio_profile_change", args=[self.profile.pk]), {
            "owner": self.other.pk, "display_name": "Updated",
        })
        self.assertEqual(response.status_code, 302)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.owner, self.user)
        response = self.client.post(reverse("admin:oblivio_profileattribute_change", args=[self.attribute.pk]), {
            "profile": other_profile.pk, "kind": "alias", "value": "Alice", "active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.attribute.refresh_from_db()
        self.assertEqual(self.attribute.profile, self.profile)

    def test_admin_rejects_normalized_duplicate(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("admin:oblivio_profileattribute_add"), {
            "profile": self.profile.pk, "kind": "alias", "value": "ALICE", "active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("value", response.context["adminform"].form.errors)

    def test_ordinary_user_cannot_access_profile_admin(self):
        self.client.force_login(self.user)
        for route in ("admin:oblivio_profile_changelist", "admin:oblivio_profileattribute_changelist"):
            response = self.client.get(reverse(route))
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(reverse("admin:login") + "?next="))
