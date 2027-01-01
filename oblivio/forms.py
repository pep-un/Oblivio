from django import forms

from .models import Match, ProfileAttribute, Resource
from .resource_urls import canonicalize_url
from .services import resource_revision, update_resource_matches


class ProfileAttributeForm(forms.ModelForm):
    contextual_help_fields = ("label",)

    class Meta:
        model = ProfileAttribute
        fields = ["kind", "value", "label", "active"]
        labels = {"label": "Label (optional)"}


class MatchAttributeChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        label = f"{obj.get_kind_display()}: {obj.value}"
        if obj.label:
            label += f" ({obj.label})"
        if not obj.active:
            label += " — Inactive"
        return label


class ResourceMatchForm(forms.ModelForm):
    class Meta:
        model = Resource
        fields = ["url"]

    url = forms.CharField(label="URL", max_length=2048, strip=False, widget=forms.URLInput)
    attributes = MatchAttributeChoiceField(
        queryset=ProfileAttribute.objects.none(), widget=forms.CheckboxSelectMultiple,
        label="Personal data", help_text="Select every attribute exposed at this URL.",
    )

    def clean_url(self):
        return canonicalize_url(self.cleaned_data["url"])


class MatchCreateForm(ResourceMatchForm):
    notes = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Notes (optional)"
    )
    field_order = ["url", "notes", "attributes"]

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        if profile:
            choices = ProfileAttribute.objects.active_for_profile(profile)
            self.fields["attributes"].queryset = choices.order_by("kind", "value", "pk")


class MatchRevisionForm(forms.Form):
    revision = forms.RegexField(regex=r"^[a-f0-9]{64}$", widget=forms.HiddenInput, max_length=64)


class MatchRowForm(forms.ModelForm):
    bulk_selected = forms.BooleanField(required=False, label="Select for bulk validation")
    notes = forms.CharField(required=False, strip=False, widget=forms.Textarea(attrs={"rows": 2}))

    class Meta:
        model = Match
        fields = ["validation_status", "notes"]
        labels = {"validation_status": "Validation"}


MatchRows = forms.inlineformset_factory(
    Resource, Match, form=MatchRowForm, extra=0, can_delete=False, edit_only=True, validate_max=True,
)


class ResourceEditForm(ResourceMatchForm, MatchRevisionForm):
    confirm_removals = forms.BooleanField(
        required=False, label="Confirm deletion of unchecked matches and their notes/history",
    )
    bulk_status = forms.ChoiceField(
        required=False, label="Bulk validation",
        choices=[("", "No bulk change"), *Match.ValidationStatus.choices],
        help_text="Overrides individual validation for selected retained rows when you save.",
    )
    bulk_all = forms.BooleanField(required=False, label="Apply to all retained matches")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        resource = self.instance
        matches = resource.matches.for_profile(resource.profile).select_related(
            "attribute", "resource"
        ).order_by("pk")
        self.rows = MatchRows(self.data if self.is_bound else None, instance=resource, queryset=matches)
        existing = self.rows.get_queryset()
        # Cap submitted rows before Django constructs forms, using the same scoped queryset.
        self.rows.max_num = self.rows.absolute_max = len(existing)
        self.initial["attributes"] = [m.attribute_id for m in existing]
        self.initial["revision"] = resource_revision(resource, existing)
        self.fields["url"].help_text = (
            "Changing the URL clears previous removal dates and resets unchanged validations to Discovered."
        )
        self.fields["attributes"].help_text = (
            "Checked attributes remain associated. Unchecked matches are permanently deleted."
        )
        self.fields["attributes"].queryset = ProfileAttribute.objects.selectable(
            resource.profile, self.initial["attributes"],
        ).order_by("kind", "value", "pk")
        for row in self.rows:
            # Django binds instances from this resource. Check the complete ordered ID
            # list below instead of looking up each submitted ID again in the database.
            row.fields["id"] = forms.IntegerField(initial=row.instance.pk, widget=forms.HiddenInput)
            if row.instance.pk:
                for field in row.visible_fields():
                    field.field.widget.attrs["aria-label"] = f"{field.label} — {row.instance.attribute}"

    def clean(self):
        data = super().clean()
        if not self.rows.is_valid():
            raise forms.ValidationError("Check the match rows and reload if the selection changed.")
        expected = [m.pk for m in self.rows.get_queryset()]
        submitted = [row.get("id") for row in self.rows.cleaned_data]
        if self.rows.initial_form_count() != len(expected) or submitted != expected:
            raise forms.ValidationError("The match selection has changed. Reload the page before saving.")
        if "attributes" in data and not data.get("confirm_removals"):
            if set(self.initial["attributes"]) - {a.pk for a in data["attributes"]}:
                self.add_error("confirm_removals", "Confirm the permanent deletion of unchecked matches.")
        return data

    def save(self, commit=True):
        resource = super().save(commit=False)
        if not commit:
            return resource
        # Apply the inline edits, association changes and bulk decisions atomically.
        resource.edit_counts = update_resource_matches(
            profile=resource.profile, resource_id=resource.pk,
            rows={r["id"]: r for r in self.rows.cleaned_data}, **self.cleaned_data,
        )
        return resource


class MatchQuickValidationForm(MatchRevisionForm):
    validation_status = forms.ChoiceField(choices=(
        (Match.ValidationStatus.CONFIRMED_POSITIVE, "Confirmed positive"),
        (Match.ValidationStatus.CONFIRMED_NEGATIVE, "Confirmed negative"),
    ))


class MatchResolutionForm(MatchRevisionForm):
    action = forms.ChoiceField(
        choices=(("remove", "Mark removed"), ("reopen", "Reopen")),
        widget=forms.HiddenInput,
    )
    note = forms.CharField(
        label="Note", widget=forms.Textarea(attrs={"rows": 4}),
        help_text="A note is required and will be appended to the existing notes.",
    )

    def __init__(self, *args, instance, **kwargs):
        initial = {
            "action": "reopen" if instance.is_resolved else "remove",
            "revision": resource_revision(instance.resource, [instance]),
        }
        initial.update(kwargs.pop("initial", {}))
        super().__init__(*args, initial=initial, **kwargs)
