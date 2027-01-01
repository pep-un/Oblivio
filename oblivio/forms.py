from django import forms

from .models import Match, Profile, ProfileAttribute
from .resource_urls import canonicalize_url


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
        return f"{label} ({obj.label})" if obj.label else label


class MatchCreateForm(forms.Form):
    url = ResourceURLField(label="URL", max_length=2048)
    notes = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Notes (optional)"
    )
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


class MatchNoteForm(forms.ModelForm):
    resource_url = forms.CharField(label="URL", disabled=True, required=False)
    personal_data = forms.CharField(
        label="Personal data", disabled=True, required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    class Meta:
        model = Match
        fields = ["resource_url", "personal_data", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 5})}
        labels = {"notes": "Notes (optional)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            attribute = self.instance.attribute
            personal_data = f"{attribute.get_kind_display()}: {attribute.value}"
            if attribute.label:
                personal_data += f" ({attribute.label})"
            self.initial.update(
                resource_url=self.instance.resource.url,
                personal_data=personal_data,
            )

    def save(self, commit=True):
        match = super().save(commit=False)
        if commit:
            # Do not rewrite other fields when all the user edited was a note.
            match.save(update_fields=["notes", "updated_at"])
        return match
