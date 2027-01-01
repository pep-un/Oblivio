from django.core.exceptions import ValidationError
from django.db import transaction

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
