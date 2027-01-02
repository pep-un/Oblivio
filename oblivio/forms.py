from django import forms
from django.core.paginator import Paginator

from .correspondence import LANGUAGES, eligible_matches
from .models import Case, Event, Match, ProfileAttribute, Resource

ProfileAttributeForm = forms.modelform_factory(
    ProfileAttribute, fields=["kind", "value", "label", "active"], labels={"label": "Label (optional)"},
)


class MatchAttributeChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        label = f" ({obj.label})" if obj.label else ""
        inactive = "" if obj.active else " — Inactive"
        return f"{obj}: {obj.value}{label}{inactive}"


class ResourceMatchForm(forms.ModelForm):
    class Meta:
        model = Resource
        fields = ["url"]

    url = forms.CharField(label="URL", max_length=2048, strip=False, widget=forms.URLInput)
    attributes = MatchAttributeChoiceField(
        queryset=ProfileAttribute.objects.none(), widget=forms.CheckboxSelectMultiple,
        label="Personal data", help_text="Select every attribute exposed at this URL.",
    )

    def paginate_attributes(self, profile, page, linked=()):
        choices = ProfileAttribute.objects.selectable(profile, linked)
        self.page = Paginator(choices.values_list("pk", flat=True), MatchRows.max_num).get_page(page)
        self.visible = set(self.page)
        self.fields["attributes"].queryset = choices.filter(pk__in=self.visible)


class MatchCreateForm(ResourceMatchForm):
    notes = forms.CharField(required=False, widget=forms.Textarea({"rows": 3}), label="Notes (optional)")
    field_order = ["url", "notes", "attributes"]

    def __init__(self, *args, profile, page=1, **kwargs):
        super().__init__(*args, **kwargs)
        self.paginate_attributes(profile, page)


class RevisionForm(forms.Form):
    revision = forms.RegexField(regex=r"^[a-f0-9]{64}$", widget=forms.HiddenInput, max_length=64)


class MatchRowForm(forms.ModelForm):
    bulk_selected = forms.BooleanField(required=False, label="Select for bulk validation")
    notes = forms.CharField(required=False, strip=False, widget=forms.Textarea({"rows": 2}))


class MatchRowSet(forms.BaseInlineFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        # Compare the entire sequence below instead of querying once per submitted ID.
        form.fields["id"] = forms.IntegerField(initial=form.instance.pk, widget=forms.HiddenInput)
        if form.instance.pk:
            for field in form.visible_fields():
                field.field.widget.attrs["aria-label"] = f"{field.label} — {form.instance.attribute}"


MatchRows = forms.inlineformset_factory(
    Resource, Match, form=MatchRowForm, formset=MatchRowSet, extra=0,
    fields=["validation_status", "notes"], labels={"validation_status": "Validation"},
    can_delete=False, edit_only=True, validate_max=True, max_num=100, absolute_max=100,
)


class ResourceEditForm(ResourceMatchForm, RevisionForm):
    confirm_removals = forms.BooleanField(
        required=False, label="Confirm deletion of unchecked matches and their notes/history",
    )
    bulk_status = forms.ChoiceField(
        required=False, label="Bulk validation",
        choices=[("", "No bulk change"), *Match.ValidationStatus.choices],
        help_text="Overrides individual validation for selected retained rows when you save.",
    )
    bulk_all = forms.BooleanField(required=False, label="Apply to all retained matches")

    def __init__(self, *args, page=1, **kwargs):
        super().__init__(*args, **kwargs)
        resource = self.instance
        matches = resource.matches.for_profile(resource.profile).order_by("pk")
        existing = matches.values_list("attribute_id", named=True) if self.is_bound else matches.snapshot()
        linked = {m.attribute_id for m in existing}
        self.paginate_attributes(resource.profile, page, linked)
        self.fields["attributes"].required = linked <= self.visible
        self.match_count = len(linked)
        if not self.is_bound:
            self.initial.update(attributes=sorted(linked & self.visible), revision=resource.revision(existing, self.visible))
        self.rows = MatchRows(
            self.data if self.is_bound else None, instance=resource, queryset=matches.filter(attribute_id__in=self.visible),
        )
        self.fields["url"].help_text = "A new URL clears removal dates and resets unchanged validations to Discovered."
        self.fields["attributes"].help_text = "Unchecked matches are permanently deleted."

    def clean(self):
        super().clean()
        if not self.rows.is_valid():
            raise forms.ValidationError("Check the match rows and reload if the selection changed.")
        expected = [m.pk for m in self.rows.get_queryset()]
        if self.rows.initial_form_count() != len(expected) or [r.get("id") for r in self.rows.cleaned_data] != expected:
            raise forms.ValidationError("The match selection has changed. Reload the page before saving.")


class MatchRevisionForm(RevisionForm, forms.ModelForm):
    class Meta:
        model = Match
        fields = []


class MatchQuickValidationForm(MatchRevisionForm):
    validation_status = forms.ChoiceField(choices=[
        choice for choice in Match.ValidationStatus.choices if choice[0] != Match.ValidationStatus.DISCOVERED
    ])


class MatchEditForm(MatchRevisionForm):
    validation_status = forms.ChoiceField(choices=Match.ValidationStatus.choices)
    notes = forms.CharField(required=False, strip=False, widget=forms.Textarea({"rows": 4}))


class MatchResolutionForm(MatchRevisionForm):
    action = forms.ChoiceField(choices=[("remove", "Mark removed"), ("reopen", "Reopen")], widget=forms.HiddenInput)
    note = forms.CharField(
        widget=forms.Textarea({"rows": 4}),
        help_text="A note is required and will be appended to the existing notes.",
    )


class CaseMatchChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return (f"#{obj.pk} · {obj.resource.url} · {obj.attribute.get_kind_display()} "
                f"({obj.attribute.value}) · {obj.get_validation_status_display()} · {obj.get_removal_display()}")


class CaseForm(RevisionForm, forms.ModelForm):
    matches = CaseMatchChoiceField(queryset=Match.objects.none(), required=False,
                                   widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Case
        fields = ["title", "description"]

    def __init__(self, *args, page=1, initial_match=None, **kwargs):
        super().__init__(*args, **kwargs)
        available = self.instance.available_matches()
        initial = None
        if initial_match:
            try:
                initial_pk = int(initial_match)
            except (TypeError, ValueError):
                initial_pk = None
            if initial_pk is not None:
                initial = available.filter(pk=initial_pk).first()
        self.match_page = Paginator(available, 100).get_page(page)
        rows = list(self.match_page)
        if initial and initial.pk not in {row.pk for row in rows}:
            rows.append(initial)
            rows.sort(key=lambda row: row.pk)
        self.visible = {row.pk for row in rows}
        self.fields["matches"].queryset = available.filter(pk__in=self.visible)
        if not self.is_bound:
            selected = [row.pk for row in rows if row.case_id]
            if initial and initial.pk not in selected:
                selected.append(initial.pk)
            self.initial["matches"] = selected
            self.initial["revision"] = self.instance.selection_revision(rows)


class CorrespondenceMatchChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        # Drafts disclose URLs and data types only, never attribute values.
        return f"#{obj.pk} · {obj.resource.url} · {obj.attribute.get_kind_display()}"


class CorrespondenceForm(forms.Form):
    kind = forms.ChoiceField(
        label="Template",
        choices=[("request", "Erasure request"), ("reminder", "Reminder")],
        widget=forms.RadioSelect,
    )
    language = forms.ChoiceField(
        label="Language", choices=list(LANGUAGES.items()), initial="en", required=False,
    )
    matches = CorrespondenceMatchChoiceField(
        queryset=Match.objects.none(), widget=forms.CheckboxSelectMultiple,
        label="Confirmed positive matches",
        help_text="Only confirmed positive matches of this case can be included.",
    )
    request_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Date of the original request, used in reminders. Leave blank to keep the placeholder.",
    )

    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        self.case = case
        self.fields["matches"].queryset = eligible_matches(case)
        if not self.is_bound:
            self.initial["matches"] = list(
                self.fields["matches"].queryset.values_list("pk", flat=True)
            )


class CaseActionForm(forms.Form):
    event_type = forms.ChoiceField(choices=[(kind.value, kind.label) for kind in Event.MANUAL_TYPES])
    comment = forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), required=False,
                              help_text="Required for comments. Add a new comment to correct an earlier entry.")
    occurred_at = forms.DateTimeField(
        required=False, widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
        help_text="Leave blank for now. Use the application's configured time zone.",
    )
