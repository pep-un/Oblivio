import socket
from unittest.mock import patch

import httpx
from django.test import Client, TestCase

from oblivio.checker import (
    CheckError,
    PageNotFound,
    UnsafeDestination,
    check_resource,
    ensure_public_url,
    fetch_text,
    normalize_text,
)
from oblivio.models import Match, Profile, User

PUBLIC_IP = "93.184.216.34"


def dns_answer(*addresses):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0)) for address in addresses]


class NormalizeTests(TestCase):
    def test_case_accents_and_whitespace(self):
        self.assertEqual(normalize_text("  John   DOE\n"), "john doe")
        self.assertEqual(normalize_text("Émile"), normalize_text("émile"))


class EnsurePublicUrlTests(TestCase):
    def test_rejects_non_public_destinations(self):
        for url in (
            "http://127.0.0.1/", "http://10.0.0.1/", "http://192.168.1.1/",
            "http://169.254.169.254/latest/meta-data", "http://[::1]/",
            "ftp://example.com/", "https://user:pass@example.com/", "not a url",
        ):
            with self.assertRaises(UnsafeDestination, msg=url):
                ensure_public_url(url)

    def test_accepts_public_ip_literal_without_dns(self):
        self.assertEqual(ensure_public_url(f"https://{PUBLIC_IP}/page"), f"https://{PUBLIC_IP}/page")

    def test_dns_answers_must_all_be_public(self):
        with patch("oblivio.checker.socket.getaddrinfo", return_value=dns_answer(PUBLIC_IP)):
            self.assertEqual(ensure_public_url("https://example.com/"), "https://example.com/")
        for answers in (dns_answer("10.0.0.5"), dns_answer(PUBLIC_IP, "192.168.0.1")):
            with patch("oblivio.checker.socket.getaddrinfo", return_value=answers):
                with self.assertRaises(UnsafeDestination):
                    ensure_public_url("https://example.com/")
        with patch("oblivio.checker.socket.getaddrinfo", side_effect=socket.gaierror):
            with self.assertRaises(CheckError):
                ensure_public_url("https://example.com/")


class FetchTextTests(TestCase):
    def fetch(self, handler, url=None):
        return fetch_text(url or f"https://{PUBLIC_IP}/a", transport=httpx.MockTransport(handler))

    def test_returns_text_without_scripts(self):
        def handler(request):
            return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                                  text="<p>John Doe</p><script>var secret=1</script>")
        text = self.fetch(handler)
        self.assertIn("John Doe", text)
        self.assertNotIn("secret", text)

    def test_follows_valid_redirects(self):
        def handler(request):
            if request.url.path == "/a":
                return httpx.Response(302, headers={"location": "/b"})
            return httpx.Response(200, headers={"content-type": "text/html"}, text="arrived")
        self.assertEqual(self.fetch(handler).strip(), "arrived")

    def test_rejects_redirect_to_private_address(self):
        def handler(request):
            return httpx.Response(302, headers={"location": "http://127.0.0.1/"})
        with self.assertRaises(UnsafeDestination):
            self.fetch(handler)

    def test_rejects_https_downgrade(self):
        def handler(request):
            return httpx.Response(302, headers={"location": f"http://{PUBLIC_IP}/b"})
        with self.assertRaises(UnsafeDestination):
            self.fetch(handler)

    def test_too_many_redirects(self):
        def handler(request):
            return httpx.Response(302, headers={"location": "/a"})
        with self.assertRaises(CheckError):
            self.fetch(handler)

    def test_http_error_and_unsupported_content(self):
        for status in (403, 500):
            with self.assertRaises(CheckError) as caught:
                self.fetch(lambda request, status=status: httpx.Response(status, text=""))
            self.assertNotIsInstance(caught.exception, PageNotFound)
        with self.assertRaises(CheckError):
            self.fetch(lambda request: httpx.Response(
                200, headers={"content-type": "application/pdf"}, content=b"%PDF"))

    def test_404_and_410_mean_page_offline(self):
        for status in (404, 410):
            with self.assertRaises(PageNotFound) as caught:
                self.fetch(lambda request, status=status: httpx.Response(status, text=""))
            self.assertEqual(str(caught.exception), f"HTTP {status}")

    def test_rejects_oversized_and_failed_downloads(self):
        with patch("oblivio.checker.MAX_BYTES", 10):
            with self.assertRaises(CheckError):
                self.fetch(lambda request: httpx.Response(
                    200, headers={"content-type": "text/html"}, text="x" * 100))

        def broken(request):
            raise httpx.ConnectError("boom", request=request)
        with self.assertRaises(CheckError):
            self.fetch(broken)


class CheckResourceTests(TestCase):
    def setUp(self):
        user = User.objects.create(username="owner")
        self.profile = Profile.objects.create(owner=user, display_name="Owner")
        self.resource = self.profile.resources.create(url="https://test.example/")
        self.matches = []
        for value in ("John Doe", "Other Value"):
            attribute = self.profile.attributes.create(kind="full_name", value=value)
            self.matches.append(self.resource.matches.create(
                attribute=attribute, validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE))

    def test_present_and_absent(self):
        results = check_resource(self.resource, self.matches, fetcher=lambda url: "<p>john   doe</p>")
        self.assertEqual([result.status for result in results], ["present", "absent"])
        self.assertEqual([result.match for result in results], self.matches)

    def test_error_applies_to_every_match(self):
        def failing(url):
            raise CheckError("boom")
        results = check_resource(self.resource, self.matches, fetcher=failing)
        self.assertEqual([(result.status, result.error) for result in results],
                         [("error", "boom"), ("error", "boom")])

    def test_page_not_found_is_offline_not_error(self):
        def gone(url):
            raise PageNotFound("HTTP 404")
        results = check_resource(self.resource, self.matches, fetcher=gone)
        self.assertEqual([(result.status, result.error) for result in results],
                         [("offline", "HTTP 404"), ("offline", "HTTP 404")])

    def test_writes_nothing(self):
        before = list(Match.objects.values_list("pk", "validation_status", "resolved_at", "notes"))
        check_resource(self.resource, self.matches, fetcher=lambda url: "John Doe")
        self.assertEqual(list(Match.objects.values_list("pk", "validation_status", "resolved_at", "notes")), before)


class CheckViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="owner")
        self.profile = Profile.objects.create(owner=self.user, display_name="Owner")
        self.client.force_login(self.user)
        self.resource = self.profile.resources.create(url="https://test.example/")
        self.attribute = self.profile.attributes.create(kind="alias", value="alias-value-1")
        self.match = self.resource.matches.create(
            attribute=self.attribute, validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)
        other_attribute = self.profile.attributes.create(kind="alias", value="alias-value-2")
        self.negative = self.resource.matches.create(
            attribute=other_attribute, validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        self.match_url = f"/matches/{self.match.pk}/check/"
        self.resource_url = f"/resources/{self.resource.pk}/check/"

    def post(self, url, page="<p>alias-value-1</p>"):
        with patch("oblivio.checker.fetch_text", return_value=page):
            return self.client.post(url)

    def test_match_check_present_and_absent(self):
        response = self.post(self.match_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Still on the page")
        self.assertEqual(len(response.context["check_results"]), 1)
        response = self.post(self.match_url, page="<p>nothing here</p>")
        self.assertContains(response, "Not found on the page")

    def test_check_error_is_displayed(self):
        with patch("oblivio.checker.fetch_text", side_effect=CheckError("boom")):
            response = self.client.post(self.match_url)
        self.assertContains(response, "Check failed: boom")

    def test_404_is_displayed_as_page_offline(self):
        with patch("oblivio.checker.fetch_text", side_effect=PageNotFound("HTTP 404")):
            response = self.client.post(self.match_url)
        self.assertContains(response, "Not found — page offline (HTTP 404)")
        self.assertNotContains(response, "Check failed")

    def test_resource_check_covers_only_positive_matches(self):
        response = self.post(self.resource_url, page="")
        self.assertEqual(len(response.context["check_results"]), 1)
        self.assertEqual(response.context["check_results"][0].match, self.match)

    def test_resource_check_without_positive_match(self):
        self.match.delete()
        response = self.post(self.resource_url)
        self.assertContains(response, "No confirmed positive match")

    def test_check_writes_nothing(self):
        before = list(Match.objects.values_list("pk", "validation_status", "resolved_at", "notes"))
        self.post(self.resource_url)
        self.assertEqual(list(Match.objects.values_list("pk", "validation_status", "resolved_at", "notes")), before)

    def test_check_routes_are_post_only(self):
        self.assertEqual(self.client.get(self.match_url).status_code, 405)
        self.assertEqual(self.client.get(self.resource_url).status_code, 405)
        self.assertEqual(self.client.post(f"/matches/{self.match.pk}/").status_code, 405)
        self.assertEqual(self.client.post(f"/resources/{self.resource.pk}/").status_code, 405)

    def test_buttons_on_detail_pages_but_not_on_edit(self):
        self.assertContains(self.client.get(f"/matches/{self.match.pk}/"), self.match_url)
        self.assertContains(self.client.get(f"/resources/{self.resource.pk}/"), self.resource_url)
        self.assertNotContains(self.client.get(f"/resources/{self.resource.pk}/edit/"), self.match_url)

    def test_scope_csrf_and_anonymous(self):
        other = User.objects.create(username="other")
        Profile.objects.create(owner=other, display_name="Other")
        self.client.force_login(other)
        self.assertEqual(self.client.post(self.match_url).status_code, 404)
        self.assertEqual(self.client.post(self.resource_url).status_code, 404)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.match_url).status_code, 403)
        self.client.logout()
        response = self.client.post(self.match_url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)
