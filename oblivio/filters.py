import re

import django_filters
from django_filters.constants import EMPTY_VALUES

from .models import Match, ProfileAttribute


class InventoryFilter(django_filters.FilterSet):
    @property
    def active_count(self):
        if not self.is_valid():
            return 0
        return sum(value not in EMPTY_VALUES for value in self.form.cleaned_data.values())

    @property
    def has_filters(self):
        return self.is_bound and (not self.is_valid() or self.active_count > 0)


class ProfileAttributeFilter(InventoryFilter):
    @property
    def qs(self):
        if self.is_bound and not self.is_valid():
            return self.queryset.none()
        return super().qs

    kind = django_filters.ChoiceFilter(
        label="Type",
        choices=ProfileAttribute.Kind.choices,
        empty_label="All types",
    )
    active = django_filters.TypedChoiceFilter(
        label="Status",
        choices=(("", "All statuses"), ("true", "Active"), ("false", "Inactive")),
        coerce=lambda value: value == "true",
    )

    class Meta:
        model = ProfileAttribute
        fields = ("kind", "active")


class MatchFilter(InventoryFilter):
    url = django_filters.CharFilter(
        field_name="resource__url", lookup_expr="icontains", label="URL", max_length=2048,
    )
    site = django_filters.CharFilter(label="Site", method="filter_site", max_length=255)
    kind = django_filters.ChoiceFilter(
        field_name="attribute__kind", label="Type",
        choices=ProfileAttribute.Kind.choices, empty_label="All types",
    )
    validation_status = django_filters.ChoiceFilter(
        label="Validation", choices=Match.ValidationStatus.choices,
        empty_label="All validations",
    )
    removal = django_filters.ChoiceFilter(
        label="Removal", method="filter_removal", empty_label="All removal states",
        choices=(("removed", "Removed"), ("not_removed", "Not removed"),
                 ("not_applicable", "Not applicable")),
    )

    class Meta:
        model = Match
        fields = ("url", "site", "kind", "validation_status", "removal")

    def filter_site(self, queryset, name, value):
        # Resource.hostname is derived from the canonical URL, not a database field.
        # Match only the hostname, excluding ports, paths, queries and fragments.
        if re.search(r"[/\?#@\[\]\s]", value):
            return queryset.none()
        literal = re.escape(value)
        hostname = rf"[^:/?#@\[\]]*{literal}[^:/?#@\[\]]*"
        ipv6 = rf"\[[0-9a-f:.]*{literal}[0-9a-f:.]*\]"
        host = ipv6 if ":" in value else rf"(?:{hostname}|{ipv6})"
        return queryset.filter(resource__url__iregex=rf"^https?://{host}(?::[0-9]+)?(?:[/?#]|$)")

    def filter_removal(self, queryset, name, value):
        positive = Match.ValidationStatus.CONFIRMED_POSITIVE
        if value == "removed":
            return queryset.filter(validation_status=positive, resolved_at__isnull=False)
        if value == "not_removed":
            return queryset.filter(validation_status=positive, resolved_at__isnull=True)
        return queryset.exclude(validation_status=positive)
