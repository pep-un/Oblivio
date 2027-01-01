from django.contrib.auth.decorators import login_required
from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "oblivio"

home = RedirectView.as_view(pattern_name="oblivio:match-list", http_method_names=["get", "head", "options"])

urlpatterns = [
    path("", login_required(home), name="foundation"),
    path("matches/", views.MatchListView.as_view(), name="match-list"),
    path("matches/new/", views.MatchCreateView.as_view(), name="match-create"),
    path("matches/<int:pk>/", views.ResourceDetailView.as_view(by_match=True), name="match-detail"),
    path("matches/<int:pk>/validation/", views.MatchValidationView.as_view(), name="match-validation"),
    path("matches/<int:pk>/resolution/", views.MatchResolutionView.as_view(), name="match-resolution"),
    path("matches/<int:pk>/delete/", views.MatchDeleteView.as_view(), name="match-delete"),
    path("matches/<int:pk>/edit/", views.MatchEditRedirectView.as_view(), name="match-edit"),
    path("resources/<int:pk>/", views.ResourceDetailView.as_view(), name="resource-detail"),
    path("resources/<int:pk>/edit/", views.ResourceEditView.as_view(), name="resource-edit"),
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path("profile/edit/", views.ProfileUpdateView.as_view(), name="profile-edit"),
    path("profile/delete/", views.ProfileDeleteView.as_view(), name="profile-delete"),
    path("profile/attributes/new/", views.ProfileAttributeCreateView.as_view(), name="attribute-create"),
    path("profile/attributes/<int:pk>/edit/", views.ProfileAttributeUpdateView.as_view(), name="attribute-edit"),
    path("profile/attributes/<int:pk>/delete/", views.ProfileAttributeDeleteView.as_view(), name="attribute-delete"),
]
