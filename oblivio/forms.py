from django import forms
from django.db.models import Q

from .models import Match, Profile, ProfileAttribute
from .resource_urls import canonicalize_url
from .services import resource_revision


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["display_name"]


class ProfileAttributeForm(forms.ModelForm):
    contextual_help_fields = ("label",)

    class Meta:
        model = ProfileAttribute
        fields = ["kind", "value", "label", "active"]
        labels = {"label": "Label (optional)"}


class ResourceURLField(forms.URLField):
    def to_python(self, value):
        if value in self.empty_values:
            return ""
        return canonicalize_url(value)


class MatchAttributeChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        label = f"{obj.get_kind_display()}: {obj.value}"
        if obj.label:
            label += f" ({obj.label})"
        if not obj.active:
            label += " — Inactive"
        return label


class ResourceMatchForm(forms.Form):
    url = ResourceURLField(label="URL", max_length=2048)
    attributes = MatchAttributeChoiceField(
        queryset=ProfileAttribute.objects.none(), widget=forms.CheckboxSelectMultiple,
        label="Personal data", help_text="Select every attribute exposed at this URL.",
    )

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["attributes"].queryset = (
            ProfileAttribute.objects.active_for_profile(profile).order_by("kind", "value", "pk")
            if profile is not None else ProfileAttribute.objects.none()
        )


class MatchCreateForm(ResourceMatchForm):
    notes = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Notes (optional)"
    )
    field_order = ["url", "notes", "attributes"]


class ResourceEditForm(ResourceMatchForm):
    confirm_removals = forms.BooleanField(
        required=False,
        label="Confirm deletion of unchecked matches and their notes/history",
    )
    revision = forms.RegexField(regex=r"^[a-f0-9]{64}$", widget=forms.HiddenInput, max_length=64)

    def __init__(self, *args, instance, profile, matches, **kwargs):
        self.instance = instance
        self.existing_ids = {match.attribute_id for match in matches}
        initial = {
            "url": instance.url,
            "attributes": sorted(self.existing_ids),
            "revision": resource_revision(instance, matches),
        }
        initial.update(kwargs.pop("initial", {}))
        super().__init__(*args, profile=profile, initial=initial, **kwargs)
        self.fields["url"].help_text = (
            "Changing the URL clears previous removal dates and resets unchanged validations to Discovered. Choose a different status below or use bulk validation to explicitly set a status."
        )
        self.fields["attributes"].help_text = (
            "Checked attributes remain associated; newly checked attributes create discovered matches. Unchecked matches are permanently deleted."
        )
        self.fields["attributes"].queryset = (
            ProfileAttribute.objects.filter(profile=profile)
            .filter(Q(active=True) | Q(pk__in=self.existing_ids))
            .order_by("kind", "value", "pk")
        )

    def clean(self):
        cleaned = super().clean()
        attributes = cleaned.get("attributes")
        if attributes is not None and (
            self.existing_ids - {attribute.pk for attribute in attributes}
        ) and not cleaned.get("confirm_removals"):
            self.add_error("confirm_removals", "Confirm the permanent deletion of unchecked matches.")
        return cleaned


class MatchRowForm(forms.Form):
    match_id = forms.IntegerField(widget=forms.HiddenInput)
    bulk_selected = forms.BooleanField(required=False, label="Select for bulk validation")
    validation_status = forms.ChoiceField(label="Validation", choices=Match.ValidationStatus.choices)
    notes = forms.CharField(required=False, strip=False, widget=forms.Textarea(attrs={"rows": 2}))


class BulkValidationForm(forms.Form):
    status = forms.ChoiceField(
        required=False, label="Bulk validation",
        choices=[("", "No bulk change"), *Match.ValidationStatus.choices],
        help_text="Overrides individual validation for selected retained rows when you save.",
    )
    all_matches = forms.BooleanField(required=False, label="Apply to all retained matches")


class MatchRevisionForm(forms.Form):
    revision = forms.RegexField(regex=r"^[a-f0-9]{64}$", widget=forms.HiddenInput, max_length=64)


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
