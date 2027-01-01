"""Conservative, offline canonicalization for public web URL records."""

import re
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator


def canonicalize_url(value: str) -> str:
    error = "Enter an unambiguous HTTP or HTTPS URL."
    # urlsplit removes some whitespace/control characters before parsing.
    if not value or len(value) > 2048 or any(
        char.isspace() or ord(char) < 32 or ord(char) == 127 or char == "\\"
        for char in value
    ):
        raise ValidationError(error)
    if re.search(r"%(?![0-9a-fA-F]{2})", value):
        raise ValidationError(error)
    try:
        parts = urlsplit(value)
        scheme = parts.scheme.lower()
        if (
            scheme not in ("http", "https")
            or not parts.hostname
            or "@" in parts.netloc
            or "%" in parts.netloc
            or parts.netloc.endswith(":")
        ):
            raise ValueError
        if "[" in parts.netloc and not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", parts.netloc):
            raise ValueError
        host = parts.hostname.encode("idna").decode("ascii").lower()
        port = parts.port
        if ":" in host:
            host = f"[{host}]"
        if port is not None and (scheme, port) not in (("http", 80), ("https", 443)):
            host = f"{host}:{port}"
        result = f"{scheme}://{host}{parts.path or '/'}"
        # Preserve even an explicit empty query; only strip the fragment.
        if "?" in value.split("#", 1)[0]:
            result += "?" + parts.query
        URLValidator(schemes=["http", "https"])(result)
        if len(result) > 2048:
            raise ValueError
    except (ValueError, UnicodeError, ValidationError):
        raise ValidationError(error) from None
    return result
