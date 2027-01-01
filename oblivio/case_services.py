"""Transactional case membership, resolution and append-only history."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

from .models import Case, Event, Match, Profile, User

MANUAL_TYPES = (
    Event.Type.COMMENT, Event.Type.REQUEST, Event.Type.REMINDER,
    Event.Type.RESPONSE, Event.Type.OTHER,
)


def available_matches(profile, case_id):
    return Match.objects.filter(
        Q(case=None) | Q(case_id=case_id),
        resource__profile=profile, attribute__profile=profile,
    ).select_related("resource", "attribute").order_by("pk")


def _locked_case(profile, case_id):
    try:
        return profile.cases.select_for_update().get(pk=case_id)
    except Case.DoesNotExist:
        raise ValidationError("Case unavailable.") from None


def _automatic(case, kind, **metadata):
    case.events.create(
        source=Event.Source.AUTO, event_type=kind, metadata=metadata,
        occurred_at=timezone.now(),
    )


@transaction.atomic
def add_action(*, profile, case_id, event_type, comment="", occurred_at=None):
    case = _locked_case(profile, case_id)
    comment = comment.strip()
    if event_type not in MANUAL_TYPES or (event_type == Event.Type.COMMENT and not comment):
        raise ValidationError("Choose a manual action and enter text for a comment.")
    now = timezone.now()
    if occurred_at and occurred_at > now:
        raise ValidationError("The occurrence cannot be in the future.")
    return case.events.create(
        source=Event.Source.MANUAL, event_type=event_type,
        comment=comment, occurred_at=occurred_at or now,
    )


def _set_resolution(case, resolve):
    case.resolved_at = timezone.now() if resolve else None
    case.save(update_fields=["resolved_at", "updated_at"])
    _automatic(case, Event.Type.RESOLVED if resolve else Event.Type.REOPENED)


@transaction.atomic
def change_resolution(*, profile, case_id, action):
    case = _locked_case(profile, case_id)
    if action == "resolve" and not case.resolved_at and case.can_resolve():
        _set_resolution(case, True)
    elif action == "reopen" and case.resolved_at:
        _set_resolution(case, False)
    else:
        raise ValidationError("This case cannot change to the requested state.")


def _reevaluate(case):
    if case.resolved_at and not case.can_resolve():
        _set_resolution(case, False)


@transaction.atomic
def save_case(*, profile, case_id, title, description, matches, revision=""):
    Profile.objects.select_for_update().get(pk=profile.pk, owner_id=profile.owner_id)
    case = _locked_case(profile, case_id) if case_id else Case(profile=profile)
    if case_id and revision != case.updated_at.isoformat():
        raise ValidationError("This case changed. Reload before editing.")
    selected = {match.pk for match in matches}
    membership = Q(pk__in=selected)
    if case_id:
        membership |= Q(case_id=case_id)
    rows = list(available_matches(profile, case_id).select_for_update().filter(membership))
    if not selected <= {row.pk for row in rows}:
        raise ValidationError("A selected match is unavailable.")
    case.title = title.strip()
    case.description = description
    case.full_clean()
    case.save()
    if not case_id:
        _automatic(case, Event.Type.CREATED)
    for row in rows:
        attach = row.pk in selected
        if attach != bool(row.case_id):
            row.case = case if attach else None
            row.save(update_fields=["case", "updated_at"])
            _automatic(case, Event.Type.ATTACHED if attach else Event.Type.DETACHED,
                       match_id=row.pk)
    _reevaluate(case)
    return case


def record_match_change(match, previous):
    """Called after saving a match inside the mutation transaction."""
    if not match.case_id:
        return
    case = _locked_case(match.resource.profile, match.case_id)
    status, removed = previous
    if status != match.validation_status:
        _automatic(case, Event.Type.VALIDATION, match_id=match.pk,
                   status=match.get_validation_status_display())
    if removed != match.is_resolved:
        _automatic(case, Event.Type.REMOVED if match.is_resolved else Event.Type.REOPENED_MATCH,
                   match_id=match.pk)
    _reevaluate(case)


# Django's collector bypasses Match.delete on queryset and parent cascades.
# post_delete runs inside the collector's transaction, after the rows disappear.
@receiver(post_delete, sender=Match)
def record_deleted_match(sender, instance, origin, **kwargs):
    if getattr(origin, "model", type(origin)) in (Profile, User):
        return
    if instance.case_id:
        case = Case.objects.select_for_update().filter(pk=instance.case_id).first()
        if case:
            _automatic(case, Event.Type.DETACHED, match_id=instance.pk)
            _reevaluate(case)
