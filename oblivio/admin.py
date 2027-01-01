from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Profile, ProfileAttribute, User

admin.site.register(User, UserAdmin)


class ProfileAdminForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = "__all__"

    def clean_owner(self):
        owner = self.cleaned_data["owner"]
        if Profile.objects.filter(owner=owner).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This account already has a profile.")
        return owner


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    form = ProfileAdminForm
    list_display = ["display_name", "owner"]

    def get_readonly_fields(self, request, obj=None):
        return ("owner",) if obj else ()


@admin.register(ProfileAttribute)
class ProfileAttributeAdmin(admin.ModelAdmin):
    list_display = ["kind", "label", "profile", "active"]
    list_filter = ["kind", "active"]

    def get_readonly_fields(self, request, obj=None):
        return ("profile",) if obj else ()
