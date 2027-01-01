from django import forms

from .models import Profile, ProfileAttribute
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
