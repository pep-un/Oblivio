"""Manual page checks: download a resource page and look for attribute values.

Simplified version of the OB-13 retrieval pipeline: HTML pages only, bounded
size and time, public destinations only, redirects revalidated. Remote content
is never stored or logged, and checks write nothing to the database.
"""

import ipaddress
import socket
import unicodedata
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from django.core.exceptions import ValidationError

from .models import Match, Resource

MAX_BYTES = 2_000_000
TIMEOUT_SECONDS = 10
MAX_REDIRECTS = 3


class CheckError(Exception):
    """A technical problem while downloading or reading a page."""


class UnsafeDestination(CheckError):
    """The destination is not a public HTTP(S) address."""


class PageNotFound(CheckError):
    """The page is offline or missing (HTTP 404/410): the check is not found."""


@dataclass
class MatchCheck:
    match: Match
    status: str  # "present", "absent", "offline" or "error"
    error: str = ""


def normalize_text(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def ensure_public_url(url):
    """Return the canonical URL or reject non-public destinations."""
    try:
        canonical = Resource.canonicalize_url(url)
    except ValidationError:
        raise UnsafeDestination("This is not a valid public web address.") from None
    host = urlsplit(canonical).hostname
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            raise CheckError("This site address could not be resolved.") from None
        addresses = {ipaddress.ip_address(info[4][0]) for info in infos}
    if not addresses or any(not address.is_global for address in addresses):
        raise UnsafeDestination("This site address is not public.")
    return canonical


def _read_page(response):
    """Return the page text or raise the typed check error for this response."""
    if response.status_code in (404, 410):
        raise PageNotFound(f"HTTP {response.status_code}")
    if response.is_error:
        raise CheckError(f"The page returned HTTP {response.status_code}.")
    content_type = response.headers.get("content-type", "")
    if "html" not in content_type and "text/plain" not in content_type:
        raise CheckError("Only HTML pages are supported for now.")
    body = b""
    for chunk in response.iter_bytes():
        body += chunk
        if len(body) > MAX_BYTES:
            raise CheckError("The page is too large to analyze.")
    return html_to_text(body)


def fetch_text(url, *, transport=None):
    """Download an HTML page and return its text, within bounded limits."""
    original_scheme = urlsplit(url).scheme
    current = ensure_public_url(url)
    with httpx.Client(transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise CheckError("The page returned an invalid redirect.")
                        current = ensure_public_url(urljoin(current, location))
                        if original_scheme == "https" and urlsplit(current).scheme != "https":
                            raise UnsafeDestination("HTTPS downgrade is not allowed.")
                        continue
                    return _read_page(response)
            except httpx.HTTPError:
                raise CheckError("The page could not be downloaded.") from None
    raise CheckError("Too many redirections.")


def html_to_text(body):
    soup = BeautifulSoup(body, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return soup.get_text(" ")


def check_resource(resource, matches, *, fetcher=None):
    """Check each match attribute value against the resource page, writing nothing."""
    fetcher = fetcher or fetch_text
    matches = list(matches)
    try:
        text = normalize_text(fetcher(resource.url))
    except PageNotFound as error:
        return [MatchCheck(match, "offline", str(error)) for match in matches]
    except CheckError as error:
        return [MatchCheck(match, "error", str(error)) for match in matches]
    results = []
    for match in matches:
        value = normalize_text(match.attribute.value)
        present = bool(value) and value in text
        results.append(MatchCheck(match, "present" if present else "absent"))
    return results
