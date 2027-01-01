import django_tables2 as tables
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html

from .models import Match, ProfileAttribute
from .services import resource_revision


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
            "actions": [
                {"url": reverse("oblivio:attribute-edit", args=[record.pk]),
                 "label": f"Edit {kind}", "title": "Edit", "icon": "pencil"},
                {"url": reverse("oblivio:attribute-delete", args=[record.pk]),
                 "label": f"Delete {kind}", "title": "Delete", "icon": "trash"},
            ],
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
    attribute_type = tables.Column(
        accessor="attribute__kind", verbose_name="Type",
        attrs={"cell": {"class": "match-col-type text-nowrap"}},
    )
    validation_status = tables.TemplateColumn(
        template_name="widgets/match_validation.html",
        extra_context=lambda record: {
            "revision": resource_revision(record.resource, [record])
            if record.validation_status == Match.ValidationStatus.DISCOVERED else "",
        },
        verbose_name="Validation",
        attrs={"cell": {"class": "match-col-validation text-nowrap"}},
    )
    removal = tables.Column(
        verbose_name="Removal", empty_values=(),
        attrs={"cell": {"class": "match-col-removal text-nowrap"}},
    )
    actions = tables.Column(
        verbose_name="Actions", empty_values=(),
        attrs={"th": {"class": "text-end"}, "td": {"class": "text-end text-nowrap"}},
    )

    class Meta:
        model = Match
        fields = ("url", "hostname", "attribute_type", "validation_status", "removal", "actions")
        orderable = False
        empty_text = "No matches yet."

    def render_attribute_type(self, record):
        return record.attribute.get_kind_display()

    def render_removal(self, record):
        return record.get_removal_display()

    def render_actions(self, record):
        actions = [
            {"url": reverse("oblivio:match-detail", args=[record.pk]),
             "label": "View match details", "title": "Details", "icon": "eye"},
            {"url": reverse("oblivio:resource-edit", args=[record.resource_id]),
             "label": "Edit matches at this URL", "title": "Edit", "icon": "pencil"},
        ]
        can_remove = record.validation_status == Match.ValidationStatus.CONFIRMED_POSITIVE and not record.is_resolved
        actions.append({
            "url": reverse("oblivio:match-resolution", args=[record.pk]) if can_remove else None,
            "label": "Mark removed", "title": "Mark removed", "icon": "check-circle",
            "disabled": not can_remove,
        })
        if record.is_resolved:
            actions.append({
                "url": reverse("oblivio:match-resolution", args=[record.pk]),
                "label": "Reopen", "title": "Reopen", "icon": "arrow-counterclockwise",
            })
        actions.append({
            "url": reverse("oblivio:match-delete", args=[record.pk]),
            "label": "Delete match", "title": "Delete", "icon": "trash",
        })
        return render_to_string("widgets/row_actions.html", {
            "group_label": "Match actions", "actions": actions,
        })
