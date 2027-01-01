from . import case_views
from django.urls import path

from .views import (
    FoundationView,
    MatchCreateView,
    MatchDetailView,
    MatchDeleteView,
    MatchResolutionView,
    MatchValidationView,
    MatchListView,
    MatchEditRedirectView,
    ProfileAttributeCreateView,
    ProfileAttributeDeleteView,
    ProfileAttributeUpdateView,
    ProfileDeleteView,
    ProfileUpdateView,
    ProfileView,
    ResourceDetailView,
    ResourceEditView,
)

app_name = "oblivio"

urlpatterns = [
    path("cases/", case_views.CaseList.as_view(), name="case-list"),
    path("cases/new/", case_views.CaseEdit.as_view(), name="case-create"),
    path("cases/<int:pk>/", case_views.CaseDetail.as_view(), name="case-detail"),
    path("cases/<int:pk>/edit/", case_views.CaseEdit.as_view(), name="case-edit"),
    path("cases/<int:pk>/delete/", case_views.CaseDelete.as_view(), name="case-delete"),
    path("cases/<int:pk>/events/", case_views.ActionCreate.as_view(), name="case-event"),
    path("cases/<int:pk>/resolution/", case_views.CaseResolution.as_view(), name="case-resolution"),
    path("", FoundationView.as_view(), name="foundation"),
    path("matches/", MatchListView.as_view(), name="match-list"),
    path("matches/new/", MatchCreateView.as_view(), name="match-create"),
    path("matches/<int:pk>/", MatchDetailView.as_view(), name="match-detail"),
    path("matches/<int:pk>/validation/", MatchValidationView.as_view(), name="match-validation"),
    path("matches/<int:pk>/resolution/", MatchResolutionView.as_view(), name="match-resolution"),
    path("matches/<int:pk>/delete/", MatchDeleteView.as_view(), name="match-delete"),
    path("matches/<int:pk>/edit/", MatchEditRedirectView.as_view(), name="match-edit"),
    path("resources/<int:pk>/", ResourceDetailView.as_view(), name="resource-detail"),
    path("resources/<int:pk>/edit/", ResourceEditView.as_view(), name="resource-edit"),
    path("profile/", ProfileView.as_view(), name="profile"),
    path("profile/edit/", ProfileUpdateView.as_view(), name="profile-edit"),
    path("profile/delete/", ProfileDeleteView.as_view(), name="profile-delete"),
    path("profile/attributes/new/", ProfileAttributeCreateView.as_view(), name="attribute-create"),
    path("profile/attributes/<int:pk>/edit/", ProfileAttributeUpdateView.as_view(), name="attribute-edit"),
    path("profile/attributes/<int:pk>/delete/", ProfileAttributeDeleteView.as_view(), name="attribute-delete"),
]
