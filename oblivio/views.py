from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import CreateView, DeleteView, DetailView, FormView, RedirectView, UpdateView, View
from django.views.generic.detail import SingleObjectMixin
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin

from .filters import MatchFilter, ProfileAttributeFilter
from .forms import (
    MatchCreateForm, MatchQuickValidationForm, MatchResolutionForm, MatchRevisionForm,
    ProfileAttributeForm, ResourceEditForm,
)
from .models import Match, Profile, ProfileAttribute
from .tables import MatchTable, ProfileAttributeTable


class FormPageMixin:
    """Supply presentation defaults to the shared form and confirmation widget."""

    http_method_names = ["get", "post", "head", "options"]
    template_name = "widgets/form.html"
    submit_label = "Save"


class FoundationView(LoginRequiredMixin, RedirectView):
    http_method_names = ["get", "head", "options"]
    pattern_name = "oblivio:match-list"


def get_current_profile(user):
    """Resolve the sole profile for the authenticated account."""
    try:
        return user.profiles.get()
    except Profile.DoesNotExist:
        return None
    except Profile.MultipleObjectsReturned:
        raise Http404("Current profile unavailable.") from None


def require_current_profile(user):
    profile = get_current_profile(user)
    if profile is None:
        raise Http404("Current profile unavailable.")
    return profile


class ProfileAccessMixin(LoginRequiredMixin):
    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)


class ProfileView(ProfileAccessMixin, FormPageMixin, CreateView):
    page_title = "Profile"
    page_heading = "Create your profile"
    submit_label = "Create profile"
    heading_compact = True
    model = Profile
    fields = ["display_name"]
    success_url = reverse_lazy("oblivio:profile")

    def get_template_names(self):
        return ["pages/profile.html"] if self.profile else super().get_template_names()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(profile=self.profile, **kwargs)
        if self.profile is None:
            return context

        filters = ProfileAttributeFilter(self.request.GET or None, queryset=self.profile.attributes.all())
        attributes = sorted(filters.qs, key=lambda a: (
            a.get_kind_display().casefold(), not a.active, a.value.casefold(), a.pk,
        ))
        context["attribute_filter"] = filters
        context["attributes_table"] = ProfileAttributeTable(
            attributes, empty_text="No attributes match these filters." if filters.has_filters else "No attributes yet.",
        )
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if self.profile is not None:
            return HttpResponseNotAllowed(["GET", "HEAD", "OPTIONS"])
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.owner = self.request.user
        return super().form_valid(form)


class CurrentProfileMixin(LoginRequiredMixin, FormPageMixin):
    model = Profile
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_object(self, queryset=None):
        return require_current_profile(self.request.user)


class ProfileUpdateView(CurrentProfileMixin, UpdateView):
    fields = ["display_name"]
    page_heading = "Edit profile name"
    heading_compact = True


class ProfileDeleteView(CurrentProfileMixin, DeleteView):
    page_heading = submit_label = "Delete profile"

    def confirmation_text(self):
        return (
            f"Delete “{self.object.display_name}” and all its personal information and exposure records? "
            "This cannot be undone."
        )


class AttributeMixin(LoginRequiredMixin, FormPageMixin):
    model = ProfileAttribute
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_queryset(self):
        return require_current_profile(self.request.user).attributes.all()

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class ProfileAttributeCreateView(AttributeMixin, CreateView):
    form_class = ProfileAttributeForm
    page_title = "Personal information"
    page_heading = "Add attribute"

    def get_form_kwargs(self):
        attribute = ProfileAttribute(profile=require_current_profile(self.request.user))
        return super().get_form_kwargs() | {"instance": attribute}


class ProfileAttributeUpdateView(AttributeMixin, UpdateView):
    form_class = ProfileAttributeForm
    page_title = "Personal information"
    page_heading = "Edit attribute"


class ProfileAttributeDeleteView(AttributeMixin, DeleteView):
    page_heading = submit_label = "Delete attribute"

    def confirmation_text(self):
        return (
            f"Delete the {self.object.get_kind_display()} attribute “{self.object.value}”? "
            "Any linked matches will also be deleted. This cannot be undone."
        )


class MatchQuerySetMixin(ProfileAccessMixin):
    model = Match

    def get_queryset(self):
        return super().get_queryset().for_profile(self.profile).select_related("resource", "attribute")


class MatchListView(MatchQuerySetMixin, SingleTableMixin, FilterView):
    template_name = "pages/matches.html"
    ordering = ("-created_at", "-pk")
    filterset_class = MatchFilter
    table_class = MatchTable

    def get_table_kwargs(self):
        return {"empty_text": "No matches match these filters."} if self.filterset.has_filters else {}

    def get_context_data(self, **kwargs):
        return super().get_context_data(source_url=settings.OBLIVIO_SOURCE_URL, **kwargs)


def database_busy_message(error):
    if "locked" not in str(error).lower():
        raise error
    return "The database is busy. Please try again."


class MatchValidationView(MatchQuerySetMixin, SingleObjectMixin, View):
    http_method_names = ["post", "options"]

    def post(self, request, *args, **kwargs):
        match = self.get_object()
        form = MatchQuickValidationForm(request.POST)
        if form.is_valid():
            try:
                match.confirm(
                    profile=self.profile,
                    revision=form.cleaned_data["revision"], status=form.cleaned_data["validation_status"],
                )
            except ValidationError as error:
                messages.error(request, error.messages[0])
            except OperationalError as error:
                messages.error(request, database_busy_message(error))
            else:
                messages.success(request, "Match validation updated.")
        else:
            messages.error(request, "Invalid validation request. Reload the page before continuing.")
        # Keep the inventory filters and page; never redirect to a submitted URL.
        query = {key: request.GET[key] for key in (*MatchFilter.base_filters, "page") if key in request.GET}
        return redirect(reverse("oblivio:match-list", query=query))


class ResourceQuerySetMixin(LoginRequiredMixin):
    @cached_property
    def profile(self):
        return require_current_profile(self.request.user)

    def get_queryset(self):
        return self.profile.resources.select_related("profile")


class ResourceDetailView(ResourceQuerySetMixin, DetailView):
    template_name = "pages/match_detail.html"
    by_match = False

    def get_object(self, queryset=None):
        if not self.by_match:
            return super().get_object(queryset)
        return get_object_or_404(
            self.get_queryset(), matches__pk=self.kwargs["pk"], matches__attribute__profile=self.profile,
        )

    def get_context_data(self, **kwargs):
        resource = self.object
        matches = resource.matches.for_profile(self.profile).select_related("attribute").order_by("pk")
        return super().get_context_data(
            resource_matches=matches, selected_id=self.kwargs["pk"] if self.by_match else None,
            **kwargs,
        )


class MatchWriteMixin(SuccessMessageMixin):
    """Handle errors after the model transaction has rolled back."""

    http_method_names = ["get", "post", "head", "options"]

    def save_matches(self, form):
        return super().form_valid(form)

    def form_valid(self, form):
        try:
            return self.save_matches(form)
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "Matches could not be saved. No changes were made.")
        except OperationalError as error:
            form.add_error(None, database_busy_message(error))
        return self.form_invalid(form)


class MatchReviewMixin(MatchWriteMixin, MatchQuerySetMixin, FormPageMixin):
    def get_initial(self):
        return super().get_initial() | {"revision": self.object.revision}


class MatchResolutionView(MatchReviewMixin, UpdateView):
    template_name = "pages/match_resolution.html"
    form_class = MatchResolutionForm
    heading_compact = True

    def get_queryset(self):
        return super().get_queryset().filter(validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)

    def page_heading(self):
        return "Reopen match" if self.object.is_resolved else "Mark match removed"

    def submit_label(self):
        return "Reopen" if self.object.is_resolved else "Mark removed"

    def get_initial(self):
        return super().get_initial() | {"action": "reopen" if self.object.is_resolved else "remove"}

    def save_matches(self, form):
        self.object.update_resolution(profile=self.profile, **form.cleaned_data)
        messages.success(self.request, "Match resolution updated.")
        return redirect(self.get_success_url())


class MatchDeleteView(MatchReviewMixin, DeleteView):
    form_class = MatchRevisionForm
    page_heading = submit_label = "Delete match"
    success_url = reverse_lazy("oblivio:match-list")

    def confirmation_text(self):
        return (
            f"Delete the {self.object.attribute.get_kind_display()} match at "
            f"{self.object.resource.url}? Its notes and validation/removal state "
            "will be permanently deleted. The URL, profile attribute and other matches remain."
        )

    def save_matches(self, form):
        self.object.delete_reviewed(profile=self.profile, **form.cleaned_data)
        messages.success(self.request, "Match deleted.")
        return redirect(self.get_success_url())


class MatchEditRedirectView(MatchQuerySetMixin, SingleObjectMixin, RedirectView):
    """Keep the former match edit URL as a scoped entry to the resource editor."""

    http_method_names = ["get", "head", "options"]

    def get_redirect_url(self, *args, **kwargs):
        return reverse("oblivio:resource-edit", args=[self.get_object().resource_id])


class ResourceEditView(MatchWriteMixin, ResourceQuerySetMixin, UpdateView):
    template_name = "pages/resource_edit.html"
    form_class = ResourceEditForm

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"page": self.request.GET.get("page")}

    def get_queryset(self):
        # Exclude an entire resource if even one linked attribute belongs elsewhere.
        inconsistent = Match.objects.exclude(attribute__profile=self.profile)
        return super().get_queryset().exclude(matches__in=inconsistent)

    def get_success_url(self):
        return self.request.get_full_path()

    def get_success_message(self, cleaned_data):
        return "Matches saved: %s added, %s removed, %s updated." % self.object.edit_counts


class MatchCreateView(MatchWriteMixin, ProfileAccessMixin, FormPageMixin, FormView):
    template_name = "pages/match_create.html"
    form_class = MatchCreateForm
    page_heading = "Add matches"
    submit_label = "Add matches"
    cancel_url = success_url = reverse_lazy("oblivio:match-list")

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"profile": self.profile}

    def save_matches(self, form):
        if self.profile is None:
            raise ValidationError("Create your profile before adding matches.")
        created, existing = self.profile.create_matches(**form.cleaned_data)
        self.success_message = f"Matches created: {created}. Already existing: {existing}."
        return super().save_matches(form)
