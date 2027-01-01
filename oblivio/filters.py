import django_filters

from .models import Match, ProfileAttribute


class ProfileAttributeFilter(django_filters.FilterSet):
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


class MatchFilter(django_filters.FilterSet):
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
        fields = ("kind", "validation_status", "removal")

    def filter_removal(self, queryset, name, value):
        positive = Match.ValidationStatus.CONFIRMED_POSITIVE
        if value == "removed":
            return queryset.filter(validation_status=positive, resolved_at__isnull=False)
        if value == "not_removed":
            return queryset.filter(validation_status=positive, resolved_at__isnull=True)
        return queryset.exclude(validation_status=positive)
