"""Trusted plain-text correspondence templates and in-memory draft rendering (F05).

Templates are versioned with the repository and receive an explicit minimal context.
User input is data, never template source. Drafts are never sent, stored or logged,
and generating one records no timeline event.
"""

from django.core.exceptions import ValidationError
from django.template.loader import render_to_string

from .models import Case, Match

LANGUAGES = {
    "en": "English",
    "fr": "Français",
    "de": "Deutsch",
    "es": "Español",
    "it": "Italiano",
}
TEMPLATE_KINDS = {"request", "reminder"}


def eligible_matches(case: Case):
    """Confirmed positive matches of the case; the only selectable draft entries."""
    return case.matches.for_profile(case.profile).filter(
        validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
    ).order_by("pk")


def render_draft(case: Case, matches, kind: str, request_date=None, language: str = "en") -> tuple[str, str]:
    """Render subject and body in memory for manual copying."""
    if kind not in TEMPLATE_KINDS:
        raise ValidationError("Choose a correspondence template.")
    if language not in LANGUAGES:
        raise ValidationError("Choose a correspondence language.")
    entries = list(matches)
    if not entries:
        raise ValidationError("Select at least one confirmed positive match.")
    eligible = {match.pk for match in eligible_matches(case)}
    if any(match.pk not in eligible for match in entries):
        raise ValidationError("Only confirmed positive matches of this case can be included.")
    context = {
        "profile_name": case.profile.display_name,
        "request_date": request_date,
        # URLs and data types only: never sensitive attribute values by default.
        "matches": [
            {"kind": match.attribute.get_kind_display(), "url": match.resource.url}
            for match in entries
        ],
    }
    template_base = f"correspondence/{language}/{kind}"
    subject = render_to_string(f"{template_base}_subject.txt", context).strip()
    body = render_to_string(f"{template_base}_body.txt", context).strip()
    return subject, body
