import re

from django_filters import CharFilter, ChoiceFilter, FilterSet, TypedChoiceFilter

from .models import Match, ProfileAttribute


class InventoryFilter(FilterSet):
    @property
    def has_filters(self):
        return self.is_bound and (not self.is_valid() or self.form.has_changed())


class ProfileAttributeFilter(InventoryFilter):
    kind = ChoiceFilter(label="Type", choices=ProfileAttribute.Kind.choices, empty_label="All types")
    active = TypedChoiceFilter(
        label="Status",
        choices=(("", "All statuses"), ("true", "Active"), ("false", "Inactive")),
        coerce=lambda value: value == "true",
    )


class MatchFilter(InventoryFilter):
    url = CharFilter(field_name="resource__url", lookup_expr="icontains", label="URL", max_length=2048)
    site = CharFilter(label="Site", method="filter_site", max_length=255)
    kind = ChoiceFilter(field_name="attribute__kind", label="Type", choices=ProfileAttribute.Kind.choices,
                        empty_label="All types")
    validation_status = ChoiceFilter(label="Validation", choices=Match.ValidationStatus.choices,
                                     empty_label="All validations")
    removal = ChoiceFilter(
        label="Removal", method="filter_removal", empty_label="All removal states",
        choices=(("removed", "Removed"), ("not_removed", "Not removed"),
                 ("not_applicable", "Not applicable")),
    )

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
        if value == "not_applicable":
            return queryset.exclude(validation_status=positive)
        return queryset.filter(validation_status=positive, resolved_at__isnull=value == "not_removed")
