from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Profile, ProfileAttribute


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["display_name"]
        widgets = {"display_name": forms.TextInput(attrs={"class": "form-control"})}


class ProfileAttributeForm(forms.ModelForm):
    class Meta:
        model = ProfileAttribute
        fields = ["kind", "value", "label", "active"]
        labels = {"label": "Label (optional)"}
        widgets = {
            "kind": forms.Select(attrs={"class": "form-select"}),
            "value": forms.TextInput(attrs={"class": "form-control"}),
            "label": forms.TextInput(attrs={"class": "form-control"}),
            "active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
