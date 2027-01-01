from django import forms

from .models import Profile, ProfileAttribute


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["display_name"]
        widgets = {"display_name": forms.TextInput(attrs={"class": "form-control form-control-sm"})}


class ProfileAttributeForm(forms.ModelForm):
    class Meta:
        model = ProfileAttribute
        fields = ["kind", "value", "active"]
