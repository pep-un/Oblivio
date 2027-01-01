from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Authentication account, independent of monitored profiles."""
