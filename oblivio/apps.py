from django.apps import AppConfig


class OblivioConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "oblivio"

    def ready(self):
        from . import case_services  # Register the match cascade receiver.
