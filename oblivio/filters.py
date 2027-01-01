import django_filters

from .models import ProfileAttribute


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
