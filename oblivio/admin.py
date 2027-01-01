from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Profile, ProfileAttribute, User

admin.site.register(User, UserAdmin)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ["display_name", "owner"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "owner":
            kwargs["queryset"] = User.objects.filter(profiles__isnull=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        return ("owner",) if obj else ()


@admin.register(ProfileAttribute)
class ProfileAttributeAdmin(admin.ModelAdmin):
    list_display = ["kind", "label", "profile", "active"]
    list_filter = ["kind", "active"]

    def get_readonly_fields(self, request, obj=None):
        return ("profile",) if obj else ()
