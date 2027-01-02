import hashlib
import re
import unicodedata
from operator import attrgetter
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models, transaction
from django.db.backends.signals import connection_created
from django.db.models.functions import SHA256
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac


@receiver(connection_created)
def register_casefold(sender, connection, **kwargs):
    # SQLite LOWER only handles ASCII.
    connection.connection.create_function("oblivio_casefold", 1, str.casefold, deterministic=True)


class User(AbstractUser):
    """Authentication account, independent of monitored profiles."""


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def lock_for_update(self, queryset):
        try:
            self.refresh_from_db(from_queryset=queryset.select_for_update())
        except self.DoesNotExist:
            raise ValidationError(f"The {self._meta.verbose_name} is no longer available.") from None


class Profile(TimestampedModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profiles")
    display_name = models.CharField(max_length=120)

    def __str__(self):
        return self.display_name

    def _lock(self) -> None:
        self.lock_for_update(Profile.objects.filter(owner_id=self.owner_id))

    def _check_attributes(self, ids, linked_ids=()):
        """Recheck form choices under the transaction before creating or moving associations."""
        if not ids or None in ids:
            raise ValidationError("Select at least one personal data attribute.")
        allowed = ProfileAttribute.objects.select_for_update().selectable(self, linked_ids)
        selected = allowed.filter(pk__in=ids).order_by("pk").values_list("pk", flat=True)
        if set(selected) != ids:
            raise ValidationError("One or more selected attributes are no longer available.")

    @transaction.atomic
    def create_matches(self, *, url: str, attributes, notes: str = "") -> tuple[int, int]:
        """Create missing matches as one unit and return created and existing counts."""
        canonical_url = Resource.canonicalize_url(url)
        self._lock()
        selected = {a.pk for a in attributes}
        self._check_attributes(selected)
        resource, created = self.resources.get_or_create(url=canonical_url)
        existing = () if created else resource.matches.values_list("attribute_id", flat=True)
        added = resource._add_matches(selected - set(existing), notes)
        return added, len(selected) - added


class ProfileAttributeQuerySet(models.QuerySet):
    def selectable(self, profile, linked_ids=()):
        """Inactive attributes may only be retained on their existing resource."""
        return self.filter(models.Q(active=True) | models.Q(pk__in=linked_ids), profile=profile).order_by("kind", "value", "pk")

    def update(self, **kwargs):
        if {"value", "value_digest"} & kwargs.keys():
            raise ValueError("Use save() when changing attribute values.")
        return super().update(**kwargs)

    def bulk_create(self, objs, **kwargs):
        if kwargs.get("update_conflicts") and "value" in (kwargs.get("update_fields") or []):
            raise ValueError("Use save() when changing attribute values.")
        objs = list(objs)
        for obj in objs:
            obj.value_digest = obj.normalized_digest()
        return super().bulk_create(objs, **kwargs)


class ProfileAttribute(TimestampedModel):
    class Kind(models.TextChoices):
        FULL_NAME = "full_name", "Full name"
        FIRST_NAME = "first_name", "First name"
        LAST_NAME = "last_name", "Last name"
        EMAIL = "email", "Email"
        PHONE = "phone", "Telephone"
        ADDRESS = "address", "Postal address"
        CITY = "city", "City"
        ALIAS = "alias", "Alias"
        OTHER = "other", "Other"

    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="attributes")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    value = models.CharField(max_length=512)
    value_digest = models.CharField(max_length=64, editable=False)
    label = models.CharField(
        max_length=120, blank=True,
        help_text="An optional description, such as Personal, Work or Former. Not used for matching.",
    )
    active = models.BooleanField(default=True)

    objects = ProfileAttributeQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["profile", "kind", "value_digest"], name="unique_profile_attribute_digest"),
        ]

    def normalized_digest(self):
        normalized = " ".join(unicodedata.normalize("NFKC", self.value or "").casefold().split())
        if not normalized:
            raise ValidationError({"value": "Enter a non-empty value."})
        return hashlib.sha256(normalized.encode()).hexdigest()

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields is None or "value" in fields or "value_digest" in fields:
            self.value_digest = self.normalized_digest()
            if fields is not None:
                kwargs["update_fields"] = {*fields, "value_digest"}
        return super().save(*args, **kwargs)

    def clean(self):
        self.value_digest = self.normalized_digest()
        scoped = ProfileAttribute.objects.filter(profile_id=self.profile_id, kind=self.kind)
        if self.pk and self.matches.exists() and not scoped.filter(pk=self.pk, value=self.value).exists():
            raise ValidationError("An attribute linked to matches cannot change its type or value.")
        if scoped.filter(value_digest=self.value_digest).exclude(pk=self.pk).exists():
            raise ValidationError({"value": "This value already exists for this attribute type."})

    def __str__(self):
        return self.get_kind_display()


class Resource(TimestampedModel):
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="resources")
    url = models.URLField(max_length=2048)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["profile", "url"], name="unique_profile_resource_url")]

    @property
    def hostname(self):
        return urlsplit(self.url).hostname

    def clean_fields(self, exclude=None):
        try:
            if "url" not in (exclude or ()):
                self.url = self.canonicalize_url(self.url)
        except ValidationError as error:
            raise ValidationError({"url": error}) from None
        super().clean_fields(exclude=exclude)

    def __str__(self):
        return self.hostname or "Resource"

    @staticmethod
    def canonicalize_url(value: str) -> str:
        error = "Enter an unambiguous HTTP or HTTPS URL."
        # urlsplit removes some whitespace/control characters before parsing.
        if not value or len(value) > 2048 or re.search(r"[\s\x00-\x1f\x7f\\]|%(?![0-9a-fA-F]{2})", value):
            raise ValidationError(error)
        try:
            parts = urlsplit(value)
            scheme = parts.scheme.lower()
            if scheme not in ("http", "https") or not parts.hostname or re.search(r"[@%]|:$", parts.netloc):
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

    def revision(self, matches, visible=()) -> str:
        """An opaque revision for rejecting stale multi-record edits."""
        identities = list(ProfileAttribute.objects.filter(profile_id=self.profile_id, pk__in=visible)
                          .order_by("pk").values_list("pk", "kind", "value", "active", "label")) if visible else []
        state = self.pk, self.url, self.updated_at, identities, matches
        return salted_hmac("oblivio.resource-edit", repr(state), algorithm="sha256").hexdigest()

    def _add_matches(self, attribute_ids, notes=""):
        return len(Match.objects.bulk_create([
            Match(resource=self, attribute_id=pk, notes=notes) for pk in sorted(attribute_ids)
        ]))

    @transaction.atomic
    def update_matches(self, *, url: str, attributes, revision: str, confirm_removals: bool,
                       rows: dict, visible: set, bulk_status: str = "", bulk_all: bool = False) -> tuple[int, int, int]:
        """Update shared resource data and its match set as a single transaction."""
        canonical_url = self.canonicalize_url(url)
        profile = self.profile
        profile._lock()
        self.lock_for_update(profile.resources)
        existing = self.matches.select_for_update().snapshot()
        if any(match.attribute__profile_id != profile.pk for match in existing):
            raise ValidationError("The resource is no longer available.")
        if not constant_time_compare(self.revision(existing, visible), revision):
            raise ValidationError("These matches have changed. Reload the page before saving.")
        if set(rows) != {m.pk for m in existing if m.attribute_id in visible}:
            raise ValidationError("The match selection has changed. Reload the page.")

        existing_ids = {m.attribute_id for m in existing}
        selected = {a.pk for a in attributes} | (existing_ids - visible)
        profile._check_attributes(selected, existing_ids)
        removed = existing_ids - selected
        retained = {m.pk for m in existing if m.attribute_id in selected}
        if removed and not confirm_removals:
            raise ValidationError({"confirm_removals": "Confirm the permanent deletion of unchecked matches."})
        bulk_targets = retained if bulk_all else {pk for pk, row in rows.items() if row["bulk_selected"]}
        if not bulk_status and (bulk_targets or bulk_all):
            raise ValidationError("Choose a bulk validation status or clear the bulk selection.")
        if bulk_status and (not bulk_targets or not bulk_targets <= retained):
            raise ValidationError("Select at least one retained match for bulk validation.")

        url_changed = self.url != canonical_url
        if url_changed:
            if profile.resources.filter(url=canonical_url).exists():
                raise ValidationError("This URL already exists. Edit that resource instead; existing histories will not be merged.")
            self.url = canonical_url
            self.save(update_fields=["url", "updated_at"])

        changed = []
        targets = retained if url_changed or bulk_all else retained & rows.keys()
        for match in self.matches.filter(pk__in=targets):
            row = rows.get(match.pk, {})
            status = row.get("validation_status", match.validation_status)
            if match.pk in bulk_targets:
                status = bulk_status
            elif url_changed and status == match.validation_status:
                status = Match.ValidationStatus.DISCOVERED
            validated = match.apply_validation(status, identity_changed=url_changed)
            notes = row.get("notes", match.notes)
            if validated or match.notes != notes:
                match.notes = notes
                match.updated_at = timezone.now()
                changed.append(match)

        Match.objects.bulk_update(changed, ["validation_status", "validation_at", "resolved_at", "notes", "updated_at"])

        if removed:
            self.matches.filter(attribute_id__in=removed).delete()
        return self._add_matches(selected - existing_ids), len(removed), len(changed)


class MatchQuerySet(models.QuerySet):
    def snapshot(self):
        return list(self.order_by("pk").annotate(note_hash=SHA256("notes")).values_list(
            *Match.REVISION_FIELDS, "note_hash", "attribute__profile_id", named=True,
        ))

    def for_profile(self, profile):
        return self.filter(resource__profile=profile, attribute__profile=profile).select_related("resource", "attribute")


class Match(TimestampedModel):
    REVISION_FIELDS = ("pk", "attribute_id", "validation_status", "validation_at", "resolved_at", "updated_at")

    class ValidationStatus(models.TextChoices):
        DISCOVERED = "discovered", "Discovered"
        CONFIRMED_POSITIVE = "confirmed_positive", "Confirmed positive"
        CONFIRMED_NEGATIVE = "confirmed_negative", "Confirmed negative"

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="matches")
    attribute = models.ForeignKey(ProfileAttribute, on_delete=models.CASCADE, related_name="matches")
    validation_status = models.CharField(
        max_length=20, choices=ValidationStatus.choices, default=ValidationStatus.DISCOVERED
    )
    validation_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    objects = MatchQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["resource", "attribute"], name="unique_resource_attribute_match"),
            models.CheckConstraint(
                condition=models.Q(resolved_at__isnull=True) | models.Q(validation_status="confirmed_positive"),
                name="match_resolution_requires_positive",
            ),
        ]
        indexes = [models.Index(fields=["resource", "validation_status"])]

    def get_absolute_url(self):
        return reverse("oblivio:match-detail", args=[self.pk])

    @property
    def is_resolved(self):
        return self.resolved_at is not None

    @property
    def is_discovered(self):
        return self.validation_status == self.ValidationStatus.DISCOVERED

    @property
    def resolution_action(self):
        if self.validation_status == self.ValidationStatus.CONFIRMED_POSITIVE:
            return "reopen" if self.is_resolved else "remove"

    def get_removal_display(self):
        return {"reopen": "Removed", "remove": "Not removed"}.get(self.resolution_action, "Not applicable")

    @property
    def revision(self):
        return self.resource.revision((*attrgetter(*self.REVISION_FIELDS)(self), self.notes))

    def apply_validation(self, status, *, identity_changed=False):
        if status not in self.ValidationStatus.values:
            raise ValidationError("Select a valid validation status.")
        if self.validation_status == status and not identity_changed:
            return False
        # A new decision or URL invalidates any previous removal.
        self.validation_status = status
        self.validation_at = None if self.is_discovered else timezone.now()
        self.resolved_at = None
        return True

    def _lock_for_review(self, profile, revision):
        """Recheck the current profile, selected match and displayed revision within a transaction."""
        profile._lock()
        self.lock_for_update(Match.objects.for_profile(profile))
        if not constant_time_compare(self.revision, revision):
            raise ValidationError("This match has changed. Reload the page before continuing.")

    @transaction.atomic
    def confirm(self, *, profile: Profile, revision: str, status: str):
        """Confirm a discovered match directly from the inventory."""
        self._lock_for_review(profile, revision)
        if not self.is_discovered or status == self.ValidationStatus.DISCOVERED:
            raise ValidationError("Only discovered matches can be confirmed using this action.")
        self.apply_validation(status)
        self.save(update_fields=["validation_status", "validation_at", "resolved_at", "updated_at"])

    @transaction.atomic
    def update_resolution(self, *, profile: Profile, revision: str, action: str, note: str):
        """Mark a confirmed positive match removed or reopen it, with a required note."""
        self._lock_for_review(profile, revision)
        note = note.strip()
        if not note:
            raise ValidationError("Enter a note for this action.")
        now = timezone.now()
        if not action or action != self.resolution_action:
            raise ValidationError("This resolution action is not available for the current match state.")
        self.resolved_at = now if action == "remove" else None
        label = "Marked removed" if self.is_resolved else "Reopened"
        entry = f"{label} ({now.isoformat(timespec='seconds')}): {note}"
        self.notes = f"{self.notes}\n\n{entry}" if self.notes else entry
        self.save(update_fields=["resolved_at", "notes", "updated_at"])

    @transaction.atomic
    def delete_reviewed(self, *, profile: Profile, revision: str):
        """Delete only the explicitly confirmed match, not its shared resource or attribute."""
        self._lock_for_review(profile, revision)
        self.delete()

    def clean(self):
        if self.resource_id and self.attribute_id and self.resource.profile_id != self.attribute.profile_id:
            raise ValidationError({"attribute": "Select an attribute from the resource's profile."})
