"""Trusted plain-text correspondence templates and in-memory draft rendering (F05).

Templates are versioned with the repository and receive an explicit minimal context.
User input is data, never template source. Drafts are never sent, stored or logged,
and generating one records no timeline event.
"""

from django.core.exceptions import ValidationError
from django.template.loader import render_to_string

from .models import Case, Match

SUBJECT_TEMPLATES = {
    "request": "correspondence/request_subject.txt",
    "reminder": "correspondence/reminder_subject.txt",
}
BODY_TEMPLATES = {
    "request": "correspondence/request_body.txt",
    "reminder": "correspondence/reminder_body.txt",
}


def eligible_matches(case: Case):
    """Confirmed positive matches of the case; the only selectable draft entries."""
    return case.matches.for_profile(case.profile).filter(
        validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE,
    ).order_by("pk")


def render_draft(case: Case, matches, kind: str, request_date=None) -> tuple[str, str]:
    """Render subject and body in memory for manual copying."""
    if kind not in BODY_TEMPLATES:
        raise ValidationError("Choose a correspondence template.")
    entries = list(matches)
    if not entries:
        raise ValidationError("Select at least one confirmed positive match.")
    eligible = {match.pk for match in eligible_matches(case)}
    if any(match.pk not in eligible for match in entries):
        raise ValidationError("Only confirmed positive matches of this case can be included.")
    context = {
        "case_title": case.title,
        "profile_name": case.profile.display_name,
        "request_date": request_date,
        # URLs and data types only: never sensitive attribute values by default.
        "matches": [
            {"kind": match.attribute.get_kind_display(), "url": match.resource.url}
            for match in entries
        ],
    }
    subject = render_to_string(SUBJECT_TEMPLATES[kind], context).strip()
    body = render_to_string(BODY_TEMPLATES[kind], context).strip()
    return subject, body
