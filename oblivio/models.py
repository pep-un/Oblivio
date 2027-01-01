import unicodedata
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models

from .resource_urls import canonicalize_url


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


class ProfileAttributeQuerySet(models.QuerySet):
    def active_for_profile(self, profile):
        return self.filter(profile=profile, active=True)


def normalize_attribute_value(value):
    """Compare equivalent strings without changing the user-entered value."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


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
                fields=["profile", "kind", "value"],
                name="unique_profile_attribute_value",
            ),
        ]

    def clean(self):
        super().clean()
        normalized = normalize_attribute_value(self.value or "")
        if not normalized:
            raise ValidationError({"value": "Enter a non-empty value."})
        if self.profile_id is None:
            return

        if self.pk and self.matches.exists():
            original = ProfileAttribute.objects.get(pk=self.pk)
            if (self.kind, self.value, self.profile_id) != (
                original.kind, original.value, original.profile_id
            ):
                raise ValidationError("An attribute linked to matches cannot change its type or value.")

        existing = ProfileAttribute.objects.filter(
            profile_id=self.profile_id, kind=self.kind
        ).exclude(pk=self.pk)
        if any(
            normalize_attribute_value(value) == normalized
            for value in existing.values_list("value", flat=True)
        ):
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

    def clean(self):
        super().clean()
        try:
            self.url = canonicalize_url(self.url)
        except ValidationError as error:
            raise ValidationError({"url": error}) from None

    def __str__(self):
        return self.hostname or "Resource"


class Match(models.Model):
    case = models.ForeignKey(
        "Case", on_delete=models.SET_NULL, null=True, blank=True, related_name="matches"
    )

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

    @property
    def is_resolved(self):
        return self.resolved_at is not None

    def get_removal_display(self):
        if self.is_resolved:
            return "Removed"
        if self.validation_status == self.ValidationStatus.CONFIRMED_POSITIVE:
            return "Not removed"
        return "Not applicable"

    def clean(self):
        super().clean()
        if (
            self.resource_id and self.attribute_id
            and self.resource.profile_id != self.attribute.profile_id
        ):
            raise ValidationError({"attribute": "Select an attribute from the resource's profile."})
        if self.case_id and self.resource_id and self.case.profile_id != self.resource.profile_id:
            raise ValidationError({"case": "Select a case from the resource's profile."})


class Case(models.Model):
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name="cases")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["profile", "resolved_at"])]

    @property
    def status(self):
        return "Resolved" if self.resolved_at else "Open"

    def can_resolve(self):
        status = Match.ValidationStatus
        relevant = self.matches.exclude(validation_status=status.CONFIRMED_NEGATIVE)
        return relevant.exists() and not relevant.filter(resolved_at=None).exists()


class Event(models.Model):
    class Source(models.TextChoices):
        MANUAL = "manual", "Manual"
        AUTO = "auto", "Automatic"

    class Type(models.TextChoices):
        COMMENT = "comment", "Comment"
        REQUEST = "request_sent", "Request sent"
        REMINDER = "reminder_sent", "Reminder sent"
        RESPONSE = "response_received", "Response received"
        OTHER = "other", "Other"
        CREATED = "created", "Case created"
        ATTACHED = "attached", "Match attached"
        DETACHED = "detached", "Match detached"
        VALIDATION = "validation", "Validation changed"
        REMOVED = "removed", "Match marked removed"
        REOPENED_MATCH = "match_reopened", "Match reopened"
        RESOLVED = "resolved", "Case resolved"
        REOPENED = "reopened", "Case reopened"

    case = models.ForeignKey(Case, on_delete=models.CASCADE, related_name="events")
    event_type = models.CharField(max_length=24, choices=Type.choices)
    source = models.CharField(max_length=8, choices=Source.choices)
    comment = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["case", "occurred_at"])]
