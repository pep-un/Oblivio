from django import forms

from .models import Profile, ProfileAttribute


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["display_name"]


class ProfileAttributeForm(forms.ModelForm):
    class Meta:
        model = ProfileAttribute
        fields = ["kind", "value", "label", "active"]
        labels = {"label": "Label (optional)"}
