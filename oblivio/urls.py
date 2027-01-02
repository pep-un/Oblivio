from django.urls import path

from . import views

app_name = "oblivio"

urlpatterns = [
    path("cases/", views.CaseList.as_view(), name="case-list"),
    path("cases/new/", views.CaseEdit.as_view(), name="case-create"),
    path("cases/<int:pk>/", views.CaseDetail.as_view(), name="case-detail"),
    path("cases/<int:pk>/edit/", views.CaseEdit.as_view(), name="case-edit"),
    path("cases/<int:pk>/delete/", views.CaseDelete.as_view(), name="case-delete"),
    path("cases/<int:pk>/events/", views.CaseAction.as_view(), name="case-event"),
    path("cases/<int:pk>/correspondence/", views.CaseCorrespondence.as_view(), name="case-correspondence"),
    path("cases/<int:pk>/resolution/", views.CaseResolution.as_view(), name="case-resolution"),
    path("", views.FoundationView.as_view(), name="foundation"),
    path("matches/", views.MatchListView.as_view(), name="match-list"),
    path("matches/new/", views.MatchCreateView.as_view(), name="match-create"),
    path("matches/new/<int:pk>/", views.MatchCreateView.as_view(require_profile=True), name="match-continue"),
    path("matches/<int:pk>/", views.MatchDetailView.as_view(), name="match-detail"),
    path("matches/<int:pk>/validation/", views.MatchValidationView.as_view(), name="match-validation"),
    path("matches/<int:pk>/resolution/", views.MatchResolutionView.as_view(), name="match-resolution"),
    path("matches/<int:pk>/delete/", views.MatchDeleteView.as_view(), name="match-delete"),
    path("matches/<int:pk>/edit/", views.MatchEditView.as_view(), name="match-edit"),
    path("resources/<int:pk>/", views.ResourceDetailView.as_view(), name="resource-detail"),
    path("resources/<int:pk>/edit/", views.ResourceEditView.as_view(), name="resource-edit"),
    path("profile/", views.ProfileView.as_view(
        require_profile=False, extra_context={"page_title": "Profile"}, page_heading="Create your profile",
        submit_label="Create profile", cancel_url=None), name="profile"),
    path("profile/edit/", views.ProfileView.as_view(), name="profile-edit"),
    path("profile/delete/", views.ProfileDeleteView.as_view(), name="profile-delete"),
    path("profile/attributes/new/", views.AttributeView.as_view(page_heading="Add attribute"), name="attribute-create"),
    path("profile/attributes/<int:pk>/edit/", views.AttributeView.as_view(), name="attribute-edit"),
    path("profile/attributes/<int:pk>/delete/", views.ProfileDeleteView.as_view(delete_label="Delete attribute"), name="attribute-delete"),
]
