import hashlib
import re
import unicodedata
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac


class User(AbstractUser):
    """Authentication account, independent of monitored profiles."""


class Profile(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profiles"
    )
    display_name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.display_name

    def _lock(self) -> None:
        if not Profile.objects.select_for_update().filter(
            pk=self.pk, owner_id=self.owner_id
        ).exists():
            raise ValidationError("The current profile is no longer available.")

    def _checked_attributes(self, attributes, linked_ids=()):
        """Recheck form choices under the transaction before creating or moving associations."""
        ids = {attribute.pk for attribute in attributes}
        if not ids or None in ids:
            raise ValidationError("Select at least one personal data attribute.")
        allowed = ProfileAttribute.objects.select_for_update().selectable(self, linked_ids)
        selected = allowed.filter(pk__in=ids).order_by("pk").values_list("pk", flat=True)
        if set(selected) != ids:
            raise ValidationError("One or more selected attributes are no longer available.")
        return ids

    @transaction.atomic
    def create_matches(self, *, url: str, attributes, notes: str = "") -> tuple[int, int]:
        """Create missing matches as one unit and return created and existing counts."""
        canonical_url = Resource.canonicalize_url(url)
        self._lock()
        selected = self._checked_attributes(attributes)
        resource, created = self.resources.get_or_create(url=canonical_url)
        existing = () if created else resource.matches.values_list("attribute_id", flat=True)
        added = resource._add_matches(selected - set(existing), notes)
        return added, len(selected) - added


class ProfileAttributeQuerySet(models.QuerySet):
    def active_for_profile(self, profile):
        return self.filter(profile=profile, active=True)

    def selectable(self, profile, linked_ids):
        """Inactive attributes may only be retained on their existing resource."""
        return self.filter(models.Q(active=True) | models.Q(pk__in=linked_ids), profile=profile)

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


class ProfileAttribute(models.Model):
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

    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="attributes"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    value = models.CharField(max_length=512)
    value_digest = models.CharField(max_length=64, editable=False)
    label = models.CharField(
        max_length=120, blank=True,
        help_text="An optional description, such as Personal, Work or Former. Not used for matching.",
    )
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ProfileAttributeQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "kind", "value_digest"],
                name="unique_profile_attribute_digest",
            ),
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
        super().clean()
        self.value_digest = self.normalized_digest()
        if self.profile_id is None:
            return

        if self.pk and self.matches.exists():
            original = ProfileAttribute.objects.get(pk=self.pk)
            if (self.kind, self.value, self.profile_id) != (
                original.kind, original.value, original.profile_id
            ):
                raise ValidationError("An attribute linked to matches cannot change its type or value.")

        if ProfileAttribute.objects.filter(
            profile_id=self.profile_id, kind=self.kind, value_digest=self.value_digest
        ).exclude(pk=self.pk).exists():
            raise ValidationError({"value": "This value already exists for this attribute type."})

    def __str__(self):
        return self.get_kind_display()


class Resource(models.Model):
    profile = models.ForeignKey(
        Profile, on_delete=models.CASCADE, related_name="resources"
    )
    url = models.URLField(max_length=2048)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["profile", "url"], name="unique_profile_resource_url"
            ),
        ]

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

    def revision(self, matches, visible=()) -> str:
        """An opaque revision for rejecting stale multi-record edits."""
        state = (
            self.pk, self.url, self.updated_at, sorted(visible),
            [
                (m.pk, m.attribute_id, m.validation_status, m.validation_at,
                 m.resolved_at, m.notes, m.updated_at)
                for m in sorted(matches, key=lambda match: match.pk)
            ],
        )
        return salted_hmac("oblivio.resource-edit", repr(state), algorithm="sha256").hexdigest()

    def _add_matches(self, attribute_ids, notes=""):
        return len(Match.objects.bulk_create([
            Match(resource=self, attribute_id=pk, notes=notes) for pk in sorted(attribute_ids)
        ]))

    @transaction.atomic
    def update_matches(
        self, *, url: str, attributes,
        revision: str, confirm_removals: bool, rows: dict, visible: set,
        bulk_status: str = "", bulk_all: bool = False,
    ) -> tuple[int, int, int]:
        """Update shared resource data and its match set as a single transaction."""
        canonical_url = self.canonicalize_url(url)
        profile = self.profile
        profile._lock()
        try:
            self.refresh_from_db(from_queryset=profile.resources.select_for_update())
        except Resource.DoesNotExist:
            raise ValidationError("The resource is no longer available.") from None

        existing = list(self.matches.select_for_update().select_related("attribute").order_by("pk"))
        if any(match.attribute.profile_id != profile.pk for match in existing):
            raise ValidationError("The resource is no longer available.")
        if not constant_time_compare(self.revision(existing, visible), revision):
            raise ValidationError("These matches have changed. Reload the page before saving.")
        if set(rows) != {m.pk for m in existing if m.attribute_id in visible}:
            raise ValidationError("The match selection has changed. Reload the page.")

        existing_ids = {match.attribute_id for match in existing}
        # Only checkboxes on this page can change membership.
        retained_elsewhere = [m.attribute for m in existing if m.attribute_id not in visible]
        attribute_ids = profile._checked_attributes([*attributes, *retained_elsewhere], existing_ids)
        removed = [match for match in existing if match.attribute_id not in attribute_ids]
        retained = [match for match in existing if match.attribute_id in attribute_ids]
        if removed and not confirm_removals:
            raise ValidationError("Confirm the permanent deletion of unchecked matches.")
        if profile.resources.filter(url=canonical_url).exclude(pk=self.pk).exists():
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

        url_changed = self.url != canonical_url
        if url_changed:
            self.url = canonical_url
            self.save(update_fields=["url", "updated_at"])

        changed = []
        for match in retained:
            row = rows.get(match.pk, {})
            requested_status = row.get("validation_status", match.validation_status)
            if match.pk in bulk_targets and bulk_status:
                requested_status = bulk_status
            elif url_changed and requested_status == match.validation_status:
                # An unchanged form value is not a new verification of a new URL.
                requested_status = Match.ValidationStatus.DISCOVERED
            fields = match.apply_validation(requested_status, identity_changed=url_changed)
            if "notes" in row and match.notes != row["notes"]:
                match.notes = row["notes"]
                fields.add("notes")
            if fields:
                match.updated_at = timezone.now()
                changed.append(match)

        Match.objects.bulk_update(
            changed, ["validation_status", "validation_at", "resolved_at", "notes", "updated_at"]
        )

        if removed:
            self.matches.filter(pk__in=[match.pk for match in removed]).delete()
        added = self._add_matches(attribute_ids - existing_ids)
        return added, len(removed), len(changed)


class MatchQuerySet(models.QuerySet):
    def for_profile(self, profile):
        if profile is None:
            return self.none()
        return self.filter(resource__profile=profile, attribute__profile=profile)


class Match(models.Model):
    class ValidationStatus(models.TextChoices):
        DISCOVERED = "discovered", "Discovered"
        CONFIRMED_POSITIVE = "confirmed_positive", "Confirmed positive"
        CONFIRMED_NEGATIVE = "confirmed_negative", "Confirmed negative"

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="matches")
    attribute = models.ForeignKey(
        ProfileAttribute, on_delete=models.CASCADE, related_name="matches"
    )
    validation_status = models.CharField(
        max_length=20, choices=ValidationStatus.choices, default=ValidationStatus.DISCOVERED
    )
    validation_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = MatchQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["resource", "attribute"], name="unique_resource_attribute_match"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(resolved_at__isnull=True)
                    | models.Q(validation_status="confirmed_positive")
                ),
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
    def is_positive(self):
        return self.validation_status == self.ValidationStatus.CONFIRMED_POSITIVE

    @property
    def can_resolve(self):
        return self.is_positive and not self.is_resolved

    def get_removal_display(self):
        if self.is_resolved:
            return "Removed"
        if self.is_positive:
            return "Not removed"
        return "Not applicable"

    @property
    def revision(self):
        return self.resource.revision([self])

    def apply_validation(self, status: str, *, identity_changed=False) -> set[str]:
        """Apply a manual validation decision without carrying resolution to a new identity."""
        if status not in self.ValidationStatus.values:
            raise ValidationError("Select a valid validation status.")
        if self.validation_status == status and not identity_changed:
            return set()

        self.validation_status = status
        self.validation_at = (
            None if status == self.ValidationStatus.DISCOVERED else timezone.now()
        )
        fields = {"validation_status", "validation_at"}
        if identity_changed or status != self.ValidationStatus.CONFIRMED_POSITIVE:
            self.resolved_at = None
            fields.add("resolved_at")
        return fields

    def _lock_for_review(self, profile, revision):
        """Recheck the current profile, selected match and displayed revision within a transaction."""
        profile._lock()
        try:
            self.refresh_from_db(
                from_queryset=Match.objects.for_profile(profile).select_for_update().select_related(
                    "resource", "attribute",
                )
            )
        except Match.DoesNotExist:
            raise ValidationError("The match is no longer available.") from None
        if not constant_time_compare(self.revision, revision):
            raise ValidationError("This match has changed. Reload the page before continuing.")

    @transaction.atomic
    def confirm(self, *, profile: Profile, revision: str, status: str):
        """Confirm a discovered match directly from the inventory."""
        self._lock_for_review(profile, revision)
        if not self.is_discovered or status not in (
            Match.ValidationStatus.CONFIRMED_POSITIVE, Match.ValidationStatus.CONFIRMED_NEGATIVE,
        ):
            raise ValidationError("Only discovered matches can be confirmed using this action.")
        fields = self.apply_validation(status)
        self.save(update_fields=fields | {"updated_at"})

    @transaction.atomic
    def update_resolution(self, *, profile: Profile, revision: str, action: str, note: str):
        """Mark a confirmed positive match removed or reopen it, with a required note."""
        self._lock_for_review(profile, revision)
        if not self.is_positive:
            raise ValidationError("Only confirmed positive matches may be marked removed or reopened.")
        note = note.strip()
        if not note:
            raise ValidationError("Enter a note for this action.")
        now = timezone.now()
        if action == "remove" and not self.is_resolved:
            self.resolved_at = now
            label = "Marked removed"
        elif action == "reopen" and self.is_resolved:
            self.resolved_at = None
            label = "Reopened"
        else:
            raise ValidationError("This resolution action is not available for the current match state.")

        entry = f"{label} ({now.isoformat(timespec='seconds')}): {note}"
        self.notes = f"{self.notes}\n\n{entry}" if self.notes else entry
        self.save(update_fields=["resolved_at", "notes", "updated_at"])

    @transaction.atomic
    def delete_reviewed(self, *, profile: Profile, revision: str):
        """Delete only the explicitly confirmed match, not its shared resource or attribute."""
        self._lock_for_review(profile, revision)
        self.delete()

    def clean(self):
        super().clean()
        if (
            self.resource_id and self.attribute_id
            and self.resource.profile_id != self.attribute.profile_id
        ):
            raise ValidationError({"attribute": "Select an attribute from the resource's profile."})
