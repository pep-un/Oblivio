import django_tables2 as tables
from django.core.paginator import Paginator

BREAK = {"td": {"class": "text-break"}}
ACTION_ATTRS = {"th": {"class": "text-end"}, "td": {"class": "text-end text-nowrap"}}


class ProfileAttributeTable(tables.Table):
    row_header = "kind"
    kind = tables.TemplateColumn(template_name="widgets/attribute_kind.html", verbose_name="Type",
                                 attrs={"td": {"class": "fw-normal"}})
    value = tables.Column(attrs=BREAK)
    active = tables.TemplateColumn(
        verbose_name="Status",
        template_code='{% if record.active %}Active{% else %}<span class="text-secondary">Inactive</span>{% endif %}',
    )
    actions = tables.TemplateColumn(template_name="widgets/attribute_actions.html", attrs=ACTION_ATTRS)

    class Meta:
        orderable = False
        empty_text = "No attributes yet."


class MatchTable(tables.Table):
    def paginate(self, paginator_class=Paginator, per_page=None, *args, **kwargs):
        # RequestConfig accepts arbitrary per_page values from the query string.
        return super().paginate(paginator_class, 25, *args, **kwargs)

    row_header = "url"
    url = tables.Column("URL", accessor="resource__url", attrs={"td": {"class": "fw-normal text-break"}})
    hostname = tables.Column("Site", accessor="resource__hostname", attrs=BREAK)
    attribute_type = tables.Column("Type", accessor="attribute__get_kind_display",
                                   attrs={"cell": {"class": "match-col-type text-nowrap"}})
    validation_status = tables.TemplateColumn(
        template_name="widgets/match_validation.html", verbose_name="Validation",
        attrs={"cell": {"class": "match-col-validation text-nowrap"}},
    )
    removal = tables.Column("Removal", accessor="get_removal_display",
                            attrs={"cell": {"class": "match-col-removal text-nowrap"}})
    actions = tables.TemplateColumn(template_name="widgets/inventory_actions.html", attrs=ACTION_ATTRS)

    class Meta:
        orderable = False
        empty_text = "No matches yet."


class CaseTable(tables.Table):
    row_header = "title"
    title = tables.Column(linkify=True, attrs=BREAK)
    status = tables.Column()
    updated_at = tables.DateTimeColumn()

    class Meta:
        orderable = False
        empty_text = "No cases yet."
