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
    validation_status = ChoiceFilter(
        label="Validation",
        choices=[("review", "To review"), ("all", "All validations"), *Match.ValidationStatus.choices],
        empty_label="All except confirmed negative",
        method="filter_validation_status",
    )
    removal = ChoiceFilter(
        label="Removal", method="filter_removal", empty_label="All removal states",
        choices=(("removed", "Removed"), ("not_removed", "Not removed"),
                 ("not_applicable", "Not applicable")),
    )
    case = ChoiceFilter(
        label="Case", method="filter_case", empty_label="All cases",
        choices=(("unassigned", "No case"), ("assigned", "Assigned to a case")),
    )

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if not self.form.cleaned_data.get("validation_status"):
            queryset = queryset.exclude(validation_status=Match.ValidationStatus.CONFIRMED_NEGATIVE)
        return queryset

    def filter_validation_status(self, queryset, name, value):
        if value == "review":
            return queryset.filter(validation_status=Match.ValidationStatus.DISCOVERED)
        if value == "all":
            return queryset
        return queryset.filter(validation_status=value)

    def filter_case(self, queryset, name, value):
        if value == "unassigned":
            return queryset.filter(case__isnull=True)
        if value == "assigned":
            return queryset.filter(case__isnull=False)
        return queryset

    def filter_site(self, queryset, name, value):
        # Canonical URLs have no credentials. Stop before a port or the end of an IPv6 literal.
        if re.search(r"[/\?#@\[\]\s]", value):
            return queryset.none()
        ipv6 = r"\[[0-9a-f:.]*"
        prefix = ipv6 if ":" in value else rf"(?:[^:/?#@\[\]]*|{ipv6})"
        return queryset.filter(resource__url__iregex=rf"^https?://{prefix}{re.escape(value)}")

    def filter_removal(self, queryset, name, value):
        positive = Match.ValidationStatus.CONFIRMED_POSITIVE
        if value == "not_applicable":
            return queryset.exclude(validation_status=positive)
        return queryset.filter(validation_status=positive, resolved_at__isnull=value == "not_removed")
