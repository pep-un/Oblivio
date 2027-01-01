from django import template
from django_filters.constants import EMPTY_VALUES


register = template.Library()


@register.filter
def active_filter_count(form):
    """Count populated, valid visible filter fields (including False and zero)."""
    if not form.is_bound or not form.is_valid():
        return 0
    return sum(
        form.cleaned_data.get(field.name) not in EMPTY_VALUES
        for field in form.visible_fields()
    )
