import django_tables2 as tables
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html

from .models import Match, ProfileAttribute


class ProfileAttributeTable(tables.Table):
    row_header = "kind"
    kind = tables.Column(verbose_name="Type", attrs={"td": {"class": "fw-normal"}})
    value = tables.Column(attrs={"td": {"class": "text-break"}})
    active = tables.Column(verbose_name="Status", empty_values=())
    actions = tables.Column(
        verbose_name="Actions",
        empty_values=(),
        attrs={"th": {"class": "text-end"}, "td": {"class": "text-end text-nowrap"}},
    )

    class Meta:
        model = ProfileAttribute
        fields = ("kind", "value", "active", "actions")
        orderable = False
        empty_text = "No attributes yet."

    def render_kind(self, record):
        badge = ""
        if record.label:
            badge = format_html(
                ' <span class="badge rounded-pill bg-secondary-subtle text-secondary-emphasis '
                'text-wrap text-break mw-100">{}</span>',
                record.label,
            )
        return format_html(
            '<span class="text-nowrap">{}</span>{}', record.get_kind_display(), badge
        )

    def render_active(self, record):
        if record.active:
            return "Active"
        return format_html('<span class="text-secondary">{}</span>', "Inactive")

    def render_actions(self, record):
        kind = record.get_kind_display()
        return render_to_string("widgets/row_actions.html", {
            "group_label": "Attribute actions",
            "edit_url": reverse("oblivio:attribute-edit", args=[record.pk]),
            "delete_url": reverse("oblivio:attribute-delete", args=[record.pk]),
            "edit_label": f"Edit {kind}",
            "delete_label": f"Delete {kind}",
        })


class MatchTable(tables.Table):
    row_header = "url"
    url = tables.Column(
        accessor="resource__url", verbose_name="URL",
        attrs={"td": {"class": "fw-normal text-break"}},
    )
    hostname = tables.Column(
        accessor="resource__hostname", verbose_name="Site",
        attrs={"td": {"class": "text-break"}},
    )
    attribute_type = tables.Column(accessor="attribute__kind", verbose_name="Type")
    validation_status = tables.Column(verbose_name="Validation")
    removal = tables.Column(verbose_name="Removal", empty_values=())

    class Meta:
        model = Match
        fields = ("url", "hostname", "attribute_type", "validation_status", "removal")
        orderable = False
        empty_text = "No matches yet."

    def render_attribute_type(self, record):
        return record.attribute.get_kind_display()

    def render_removal(self, record):
        if record.is_resolved:
            return "Removed"
        if record.validation_status == Match.ValidationStatus.CONFIRMED_POSITIVE:
            return "Not removed"
        return "Not applicable"
