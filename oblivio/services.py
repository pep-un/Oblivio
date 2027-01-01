from secrets import compare_digest

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .case_services import record_match_change
from .models import Match, Profile, ProfileAttribute, Resource
from .resource_urls import canonicalize_url


@transaction.atomic
def create_matches(*, profile: Profile, url: str, attributes, notes: str = "") -> tuple[int, int]:
    """Create missing matches as one unit; return (created, existing)."""
    canonical_url = canonicalize_url(url)
    attribute_ids = {attribute.pk for attribute in attributes}
    if not attribute_ids or None in attribute_ids:
        raise ValidationError("Select at least one active attribute.")
    # Recheck the profile and all choices; a bound form may have become stale.
    if not Profile.objects.select_for_update().filter(
        pk=profile.pk, owner_id=profile.owner_id
    ).exists():
        raise ValidationError("The current profile is no longer available.")
    selected = list(
        ProfileAttribute.objects.active_for_profile(profile)
        .select_for_update().filter(pk__in=attribute_ids).order_by("pk")
    )
    if len(selected) != len(attribute_ids):
        raise ValidationError("One or more selected attributes are no longer available.")

    resource, _ = Resource.objects.get_or_create(profile=profile, url=canonical_url)
    created_count = 0
    for attribute in selected:
        _, created = Match.objects.get_or_create(
            resource=resource, attribute=attribute, defaults={"notes": notes}
        )
        created_count += int(created)
    return created_count, len(selected) - created_count


def apply_match_validation(match: Match, status: str, *, identity_changed=False) -> set[str]:
    """Apply a manual validation decision without carrying resolution to a new identity."""
    if status not in Match.ValidationStatus.values:
        raise ValidationError("Select a valid validation status.")
    if match.validation_status == status and not identity_changed:
        return set()

    match.validation_status = status
    match.validation_at = (
        None if status == Match.ValidationStatus.DISCOVERED else timezone.now()
    )
    fields = {"validation_status", "validation_at"}
    if identity_changed or status != Match.ValidationStatus.CONFIRMED_POSITIVE:
        match.resolved_at = None
        fields.add("resolved_at")
    return fields


def resource_revision(resource: Resource, matches) -> str:
    """An opaque revision for rejecting stale multi-record edits."""
    state = (
        resource.pk, resource.url, resource.updated_at,
        [
            (m.pk, m.attribute_id, m.validation_status, m.validation_at,
             m.resolved_at, m.notes, m.updated_at)
            for m in sorted(matches, key=lambda match: match.pk)
        ],
    )
    return salted_hmac("oblivio.resource-edit", repr(state), algorithm="sha256").hexdigest()


@transaction.atomic
def update_resource_matches(
    *, profile: Profile, resource_id: int, url: str, attributes,
    revision: str, confirm_removals: bool, rows: dict,
    bulk_status: str = "", bulk_all: bool = False,
) -> tuple[int, int, int]:
    """Update shared resource data and its match set as a single transaction."""
    canonical_url = canonicalize_url(url)
    if not Profile.objects.select_for_update().filter(
        pk=profile.pk, owner_id=profile.owner_id
    ).exists():
        raise ValidationError("The current profile is no longer available.")
    try:
        resource = Resource.objects.select_for_update().get(pk=resource_id, profile=profile)
    except Resource.DoesNotExist:
        raise ValidationError("The resource is no longer available.") from None

    existing = list(resource.matches.select_for_update().select_related("attribute").order_by("pk"))
    if any(match.attribute.profile_id != profile.pk for match in existing):
        raise ValidationError("The resource is no longer available.")
    if not revision.isascii() or not compare_digest(resource_revision(resource, existing), revision):
        raise ValidationError("These matches have changed. Reload the page before saving.")
    if set(rows) != {match.pk for match in existing}:
        raise ValidationError("The match selection has changed. Reload the page.")

    attribute_ids = {attribute.pk for attribute in attributes}
    existing_ids = {match.attribute_id for match in existing}
    if not attribute_ids or None in attribute_ids:
        raise ValidationError("Select at least one personal data attribute.")
    allowed_ids = set(
        ProfileAttribute.objects.select_for_update().filter(profile=profile, pk__in=attribute_ids)
        .filter(Q(active=True) | Q(pk__in=existing_ids)).values_list("pk", flat=True)
    )
    if allowed_ids != attribute_ids:
        raise ValidationError("One or more selected attributes are no longer available.")

    removed = [match for match in existing if match.attribute_id not in attribute_ids]
    retained = [match for match in existing if match.attribute_id in attribute_ids]
    if removed and not confirm_removals:
        raise ValidationError("Confirm the permanent deletion of unchecked matches.")
    if Resource.objects.filter(profile=profile, url=canonical_url).exclude(pk=resource.pk).exists():
        raise ValidationError("This URL already exists. Edit that resource instead; existing histories will not be merged.")

    marked = {pk for pk, row in rows.items() if row["bulk_selected"]}
    retained_pks = {match.pk for match in retained}
    if bulk_status and bulk_status not in Match.ValidationStatus.values:
        raise ValidationError("Select a valid bulk validation status.")
    if not bulk_status and (marked or bulk_all):
        raise ValidationError("Choose a bulk validation status or clear the bulk selection.")
    bulk_targets = retained_pks if bulk_all else marked
    if bulk_status and (not bulk_targets or not bulk_targets <= retained_pks):
        raise ValidationError("Select at least one retained match for bulk validation.")

    url_changed = resource.url != canonical_url
    if url_changed:
        resource.url = canonical_url
        resource.save(update_fields=["url", "updated_at"])

    updated_count = 0
    for match in retained:
        row = rows[match.pk]
        requested_status = row["validation_status"]
        if match.pk in bulk_targets and bulk_status:
            requested_status = bulk_status
        elif url_changed and requested_status == match.validation_status:
            # An unchanged form value is not a new verification of a new URL.
            requested_status = Match.ValidationStatus.DISCOVERED
        previous = (match.validation_status, match.is_resolved)
        fields = apply_match_validation(match, requested_status, identity_changed=url_changed)
        if match.notes != row["notes"]:
            match.notes = row["notes"]
            fields.add("notes")
        if fields:
            match.save(update_fields=fields | {"updated_at"})
            record_match_change(match, previous)
            updated_count += 1

    if removed:
        Match.objects.filter(pk__in=[match.pk for match in removed]).delete()
    new_ids = attribute_ids - existing_ids
    for attribute_id in sorted(new_ids):
        Match.objects.create(resource=resource, attribute_id=attribute_id)
    return len(new_ids), len(removed), updated_count


def _lock_review_match(*, profile: Profile, match_id: int, revision: str) -> Match:
    """Recheck the current profile, selected match and displayed revision within a transaction."""
    if not Profile.objects.select_for_update().filter(
        pk=profile.pk, owner_id=profile.owner_id
    ).exists():
        raise ValidationError("The current profile is no longer available.")
    try:
        match = Match.objects.select_for_update().select_related("resource", "attribute").get(
            pk=match_id, resource__profile=profile, attribute__profile=profile
        )
    except Match.DoesNotExist:
        raise ValidationError("The match is no longer available.") from None
    if not revision.isascii() or not compare_digest(
        resource_revision(match.resource, [match]), revision
    ):
        raise ValidationError("This match has changed. Reload the page before continuing.")
    return match


@transaction.atomic
def confirm_discovered_match(*, profile: Profile, match_id: int, revision: str, status: str):
    """Confirm a discovered match directly from the inventory."""
    match = _lock_review_match(profile=profile, match_id=match_id, revision=revision)
    if match.validation_status != Match.ValidationStatus.DISCOVERED or status not in (
        Match.ValidationStatus.CONFIRMED_POSITIVE, Match.ValidationStatus.CONFIRMED_NEGATIVE,
    ):
        raise ValidationError("Only discovered matches can be confirmed using this action.")
    previous = (match.validation_status, match.is_resolved)
    fields = apply_match_validation(match, status)
    match.save(update_fields=fields | {"updated_at"})
    record_match_change(match, previous)


@transaction.atomic
def update_match_resolution(*, profile: Profile, match_id: int, revision: str, action: str, note: str):
    """Mark a confirmed positive match removed or reopen it, with a required note."""
    match = _lock_review_match(profile=profile, match_id=match_id, revision=revision)
    if match.validation_status != Match.ValidationStatus.CONFIRMED_POSITIVE:
        raise ValidationError("Only confirmed positive matches may be marked removed or reopened.")
    note = note.strip()
    if not note:
        raise ValidationError("Enter a note for this action.")
    now = timezone.now()
    previous = (match.validation_status, match.is_resolved)
    if action == "remove" and not match.is_resolved:
        match.resolved_at = now
        label = "Marked removed"
    elif action == "reopen" and match.is_resolved:
        match.resolved_at = None
        label = "Reopened"
    else:
        raise ValidationError("This resolution action is not available for the current match state.")

    entry = f"{label} ({now.isoformat(timespec='seconds')}): {note}"
    match.notes = f"{match.notes}\n\n{entry}" if match.notes else entry
    match.save(update_fields=["resolved_at", "notes", "updated_at"])
    record_match_change(match, previous)


@transaction.atomic
def delete_match(*, profile: Profile, match_id: int, revision: str):
    """Delete only the explicitly confirmed match, not its shared resource or attribute."""
    match = _lock_review_match(profile=profile, match_id=match_id, revision=revision)
    match.delete()
