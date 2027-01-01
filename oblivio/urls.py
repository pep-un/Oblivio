from django.urls import path

from .views import FoundationView

app_name = "oblivio"

urlpatterns = [
    path("", FoundationView.as_view(), name="foundation"),
]
