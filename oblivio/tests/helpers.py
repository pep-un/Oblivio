from django.contrib.auth import get_user_model

from oblivio.models import Profile


def create_owner(username, display_name):
    user = get_user_model().objects.create_user(username=username)
    return user, Profile.objects.create(owner=user, display_name=display_name)


def editor_payload(form):
    """Submit the actual bound field names and values of an unmodified editor."""
    forms = [form, form.rows.management_form, *form.rows]
    return {
        field.html_name: field.value()
        for item in forms for field in item
        if field.value() is not None and field.value() is not False
    }
