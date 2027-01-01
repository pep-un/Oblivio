import unicodedata

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models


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
