import django_tables2 as tables

from .models import ProfileAttribute


class ProfileAttributeTable(tables.Table):
    kind = tables.TemplateColumn(
        template_name="tables/attribute_kind.html",
        verbose_name="Type",
        attrs={"td": {"class": "fw-normal"}},
    )
    value = tables.Column(attrs={"td": {"class": "text-break"}})
    active = tables.TemplateColumn(
        template_name="tables/attribute_status.html", verbose_name="Status"
    )
    actions = tables.TemplateColumn(
        template_name="tables/attribute_actions.html",
        verbose_name="Actions",
        attrs={"th": {"class": "text-end"}, "td": {"class": "text-end text-nowrap"}},
    )

    class Meta:
        model = ProfileAttribute
        fields = ("kind", "value", "active", "actions")
        template_name = "tables/profile_attributes.html"
        orderable = False
        empty_text = "No attributes yet."
