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
from django_tables2 import SingleTableView

from .filters import MatchFilter, ProfileAttributeFilter
from .forms import (
    MatchCreateForm, MatchQuickValidationForm, MatchResolutionForm, MatchRevisionForm,
    ProfileAttributeForm, ResourceEditForm,
)
from .mixins import FormPageMixin, OwnerScopedQuerySetMixin
from .models import Match, Profile, ProfileAttribute, Resource
from .services import (
    confirm_discovered_match, create_matches, delete_match, resource_revision,
    update_match_resolution,
)
from .tables import MatchTable, ProfileAttributeTable


class FoundationView(LoginRequiredMixin, RedirectView):
    http_method_names = ["get", "head", "options"]
    pattern_name = "oblivio:match-list"


def get_current_profile(user):
    """Resolve the sole profile for the authenticated account."""
    try:
        return Profile.objects.get(owner=user)
    except Profile.DoesNotExist:
        return None
    except Profile.MultipleObjectsReturned:
        raise Http404("Current profile unavailable.") from None


def require_current_profile(user):
    profile = get_current_profile(user)
    if profile is None:
        raise Http404("Current profile unavailable.")
    return profile


class ProfileView(LoginRequiredMixin, FormPageMixin, CreateView):
    page_title = "Profile"
    page_heading = "Create your profile"
    submit_label = "Create profile"
    heading_compact = True
    model = Profile
    fields = ["display_name"]
    success_url = reverse_lazy("oblivio:profile")

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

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


class AttributeMixin(OwnerScopedQuerySetMixin, FormPageMixin):
    model = ProfileAttribute
    owner_lookup = "profile__owner_id"
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_queryset(self):
        return super().get_queryset().filter(profile=require_current_profile(self.request.user))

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


class MatchQuerySetMixin(OwnerScopedQuerySetMixin):
    model = Match
    owner_lookup = "resource__profile__owner_id"

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

    def get_queryset(self):
        return super().get_queryset().for_profile(self.profile).select_related("resource", "attribute")


class MatchListView(MatchQuerySetMixin, SingleTableView):
    template_name = "pages/matches.html"
    table_class = MatchTable

    def get_queryset(self):
        queryset = super().get_queryset().order_by("-created_at", "-pk")
        self.match_filter = MatchFilter(self.request.GET or None, queryset=queryset)
        return self.match_filter.qs

    def get_table_kwargs(self):
        return {"empty_text": "No matches match these filters."} if self.match_filter.has_filters else {}

    def get_table(self, **kwargs):
        # Keep the page size fixed; django-tables2's default RequestConfig also
        # accepts an unbounded per_page query parameter.
        table = self.get_table_class()(data=self.get_table_data(), **kwargs)
        table.paginate(per_page=25)
        table.page = table.paginator.get_page(self.request.GET.get("page"))
        return table

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            profile=self.profile,
            match_filter=self.match_filter,
            source_url=settings.OBLIVIO_SOURCE_URL,
            **kwargs,
        )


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
                confirm_discovered_match(
                    profile=self.profile, match_id=match.pk,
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


class ResourceQuerySetMixin(OwnerScopedQuerySetMixin):
    model = Resource
    owner_lookup = "profile__owner_id"

    @cached_property
    def profile(self):
        return require_current_profile(self.request.user)

    def get_queryset(self):
        return super().get_queryset().filter(profile=self.profile).select_related("profile")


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
    """Handle errors after the service transaction has rolled back."""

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


class MatchResolutionView(MatchWriteMixin, MatchQuerySetMixin, FormPageMixin, UpdateView):
    template_name = "pages/match_resolution.html"
    form_class = MatchResolutionForm
    heading_compact = True

    def get_queryset(self):
        return super().get_queryset().filter(validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)

    def page_heading(self):
        return "Reopen match" if self.object.is_resolved else "Mark match removed"

    def submit_label(self):
        return "Reopen" if self.object.is_resolved else "Mark removed"

    def save_matches(self, form):
        update_match_resolution(profile=self.profile, match_id=self.object.pk, **form.cleaned_data)
        messages.success(self.request, "Match resolution updated.")
        return redirect(self.get_success_url())


class MatchDeleteView(MatchWriteMixin, MatchQuerySetMixin, FormPageMixin, DeleteView):
    form_class = MatchRevisionForm
    page_heading = submit_label = "Delete match"
    success_url = reverse_lazy("oblivio:match-list")

    def get_initial(self):
        return super().get_initial() | {
            "revision": resource_revision(self.object.resource, [self.object])
        }

    def confirmation_text(self):
        return (
            f"Delete the {self.object.attribute.get_kind_display()} match at "
            f"{self.object.resource.url}? Its notes and validation/removal state "
            "will be permanently deleted. The URL, profile attribute and other matches remain."
        )

    def save_matches(self, form):
        delete_match(profile=self.profile, match_id=self.object.pk, **form.cleaned_data)
        messages.success(self.request, "Match deleted.")
        return redirect(self.success_url)


class MatchEditRedirectView(MatchQuerySetMixin, SingleObjectMixin, RedirectView):
    """Keep the former match edit URL as a scoped entry to the resource editor."""

    http_method_names = ["get", "head", "options"]

    def get_redirect_url(self, *args, **kwargs):
        return reverse("oblivio:resource-edit", args=[self.get_object().resource_id])


class ResourceEditView(MatchWriteMixin, ResourceQuerySetMixin, UpdateView):
    template_name = "pages/resource_edit.html"
    form_class = ResourceEditForm

    def get_queryset(self):
        # Exclude an entire resource if even one linked attribute belongs elsewhere.
        inconsistent = Match.objects.exclude(attribute__profile=self.profile)
        return super().get_queryset().exclude(matches__in=inconsistent)

    def get_success_url(self):
        return reverse("oblivio:resource-edit", args=[self.object.pk])

    def get_success_message(self, cleaned_data):
        return "Matches saved: %s added, %s removed, %s updated." % self.object.edit_counts


class MatchCreateView(MatchWriteMixin, LoginRequiredMixin, FormPageMixin, FormView):
    template_name = "pages/match_create.html"
    form_class = MatchCreateForm
    page_heading = "Add matches"
    submit_label = "Add matches"
    cancel_url = success_url = reverse_lazy("oblivio:match-list")

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"profile": self.profile}

    def save_matches(self, form):
        if self.profile is None:
            raise ValidationError("Create your profile before adding matches.")
        created, existing = create_matches(profile=self.profile, **form.cleaned_data)
        self.success_message = f"Matches created: {created}. Already existing: {existing}."
        return super().save_matches(form)
