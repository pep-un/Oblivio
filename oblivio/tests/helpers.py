from django.contrib.auth import get_user_model

from oblivio.models import Profile


def create_owner(username, display_name):
    user = get_user_model().objects.create_user(username=username)
    return user, Profile.objects.create(owner=user, display_name=display_name)
