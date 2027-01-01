from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.forms import formset_factory
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import CreateView, DeleteView, DetailView, FormView, RedirectView, UpdateView, View
from django.views.generic.detail import SingleObjectMixin
from django_tables2 import SingleTableView

from .filters import MatchFilter, ProfileAttributeFilter
from .forms import (
    BulkValidationForm, MatchCreateForm, MatchQuickValidationForm, MatchResolutionForm, MatchRevisionForm,
    MatchRowForm, ProfileAttributeForm,
    ProfileForm, ResourceEditForm,
)
from .mixins import FormPageMixin, OwnerScopedQuerySetMixin
from .models import Match, Profile, ProfileAttribute, Resource
from .services import (
    confirm_discovered_match, create_matches, delete_match, resource_revision,
    update_match_resolution, update_resource_matches,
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


class ProfileView(LoginRequiredMixin, FormPageMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    page_title = "Profile"
    page_heading = "Create your profile"
    submit_label = "Create profile"
    heading_compact = True
    form_class = ProfileForm
    success_url = reverse_lazy("oblivio:profile")

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

    def get_template_names(self):
        return ["pages/profile.html"] if self.profile else super().get_template_names()

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"instance": Profile(owner=self.request.user)}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(profile=self.profile, **kwargs)
        if self.profile is None:
            return context

        # Scope the queryset before applying any user-controlled filter.
        attribute_filter = ProfileAttributeFilter(
            self.request.GET or None, queryset=self.profile.attributes.all()
        )
        invalid = attribute_filter.is_bound and not attribute_filter.is_valid()
        attributes = sorted(
            attribute_filter.queryset.none() if invalid else attribute_filter.qs,
            key=lambda attribute: (
                attribute.get_kind_display().casefold(),
                not attribute.active,
                attribute.value.casefold(),
                attribute.pk,
            ),
        )
        filtered = attribute_filter.is_bound and (
            invalid or attribute_filter.form.has_changed()
        )
        context.update(
            attribute_filter=attribute_filter,
            attributes_table=ProfileAttributeTable(
                attributes,
                empty_text=(
                    "No attributes match these filters." if filtered else "No attributes yet."
                ),
            ),
        )
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if self.profile is not None:
            return HttpResponseNotAllowed(["GET", "HEAD", "OPTIONS"])
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)


class ProfileUpdateView(LoginRequiredMixin, FormPageMixin, UpdateView):
    http_method_names = ["get", "post", "head", "options"]
    model = Profile
    form_class = ProfileForm
    page_heading = "Edit profile name"
    heading_compact = True
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_object(self, queryset=None):
        return require_current_profile(self.request.user)


class ProfileDeleteView(LoginRequiredMixin, FormPageMixin, DeleteView):
    http_method_names = ["get", "post", "head", "options"]
    model = Profile
    page_heading = submit_label = "Delete profile"
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_object(self, queryset=None):
        return require_current_profile(self.request.user)

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            confirmation_text=(
                f"Delete “{self.object.display_name}” and all its personal information and exposure records? "
                "This cannot be undone."
            ),
            **kwargs,
        )


class ProfileAttributeCreateView(LoginRequiredMixin, FormPageMixin, CreateView):
    http_method_names = ["get", "post", "head", "options"]
    model = ProfileAttribute
    form_class = ProfileAttributeForm
    page_title = "Personal information"
    page_heading = "Add attribute"
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_form_kwargs(self):
        attribute = ProfileAttribute(profile=require_current_profile(self.request.user))
        return super().get_form_kwargs() | {"instance": attribute}

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class ProfileAttributeObjectMixin(OwnerScopedQuerySetMixin):
    http_method_names = ["get", "post", "head", "options"]
    model = ProfileAttribute
    owner_lookup = "profile__owner_id"
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    def get_queryset(self):
        return super().get_queryset().filter(
            profile=require_current_profile(self.request.user)
        )


class ProfileAttributeUpdateView(ProfileAttributeObjectMixin, FormPageMixin, UpdateView):
    form_class = ProfileAttributeForm
    page_title = "Personal information"
    page_heading = "Edit attribute"

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class ProfileAttributeDeleteView(ProfileAttributeObjectMixin, FormPageMixin, DeleteView):
    page_heading = submit_label = "Delete attribute"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            confirmation_text=(
                f"Delete the {self.object.get_kind_display()} attribute “{self.object.value}”? "
                "Any linked matches will also be deleted. This cannot be undone."
            ),
            **kwargs,
        )


class MatchQuerySetMixin(OwnerScopedQuerySetMixin):
    model = Match
    owner_lookup = "resource__profile__owner_id"

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.profile is None:
            return queryset.none()
        return queryset.filter(
            resource__profile=self.profile, attribute__profile=self.profile
        ).select_related("resource", "attribute")


class MatchListView(MatchQuerySetMixin, SingleTableView):
    template_name = "pages/matches.html"
    table_class = MatchTable

    def get_queryset(self):
        queryset = super().get_queryset().order_by("-created_at", "-pk")
        self.match_filter = MatchFilter(self.request.GET or None, queryset=queryset)
        if self.match_filter.is_bound and not self.match_filter.is_valid():
            return queryset.none()
        return self.match_filter.qs

    def get_table_kwargs(self):
        filtered = self.match_filter.is_bound and (
            not self.match_filter.is_valid() or self.match_filter.form.has_changed()
        )
        return {"empty_text": "No matches match these filters." if filtered else "No matches yet."}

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
        return super().get_queryset().filter(profile=self.profile)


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
        matches = resource.matches.filter(
            attribute__profile_id=resource.profile_id
        ).select_related("attribute").order_by("pk")
        return super().get_context_data(
            resource_matches=matches, selected_id=self.kwargs["pk"] if self.by_match else None,
            **kwargs,
        )


class MatchWriteMixin:
    """Handle errors after the service transaction has rolled back."""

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
    form_class = MatchResolutionForm
    http_method_names = ["get", "post", "head", "options"]
    heading_compact = True

    def get_object(self, queryset=None):
        match = super().get_object(queryset)
        if not match.is_positive:
            raise Http404("Resolution unavailable.")
        return match

    @property
    def page_heading(self):
        return "Reopen match" if self.object.is_resolved else "Mark match removed"

    @property
    def submit_label(self):
        return "Reopen" if self.object.is_resolved else "Mark removed"

    @property
    def cancel_url(self):
        return self.get_success_url()

    def get_success_url(self):
        return reverse_lazy("oblivio:match-detail", args=[self.object.pk])

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            form_notice=f"{self.object.attribute.get_kind_display()} at {self.object.resource.url}",
            form_notice_url=self.get_success_url(),
            form_notice_link="Match details",
            **kwargs,
        )

    def save_matches(self, form):
        update_match_resolution(profile=self.profile, match_id=self.object.pk, **form.cleaned_data)
        messages.success(self.request, "Match resolution updated.")
        return redirect(self.get_success_url())


class MatchDeleteView(MatchWriteMixin, MatchQuerySetMixin, FormPageMixin, DeleteView):
    form_class = MatchRevisionForm
    http_method_names = ["get", "post", "head", "options"]
    page_heading = submit_label = "Delete match"
    success_url = reverse_lazy("oblivio:match-list")

    @property
    def cancel_url(self):
        return reverse_lazy("oblivio:match-detail", args=[self.object.pk])

    def get_initial(self):
        return super().get_initial() | {
            "revision": resource_revision(self.object.resource, [self.object])
        }

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            confirmation_text=(
                f"Delete the {self.object.attribute.get_kind_display()} match at "
                f"{self.object.resource.url}? Its notes and validation/removal state "
                "will be permanently deleted. The URL, profile attribute and other matches remain."
            ),
            **kwargs,
        )

    def save_matches(self, form):
        delete_match(profile=self.profile, match_id=self.object.pk, **form.cleaned_data)
        messages.success(self.request, "Match deleted.")
        return redirect(self.success_url)


class MatchEditRedirectView(MatchQuerySetMixin, DetailView):
    """Keep the former match edit URL as a scoped entry to the resource editor."""

    http_method_names = ["get", "head", "options"]

    def get(self, request, *args, **kwargs):
        match = self.get_object()
        return redirect("oblivio:resource-edit", pk=match.resource_id)


class ResourceEditView(MatchWriteMixin, ResourceQuerySetMixin, UpdateView):
    template_name = "pages/resource_edit.html"
    form_class = ResourceEditForm
    http_method_names = ["get", "post", "head", "options"]

    def get_object(self, queryset=None):
        resource = super().get_object(queryset)
        # Changing a URL must not affect an inconsistent foreign association.
        if resource.matches.exclude(attribute__profile=self.profile).exists():
            raise Http404("Resource unavailable.")
        return resource

    @cached_property
    def matches(self):
        return list(self.object.matches.select_related("attribute").order_by("pk"))

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"profile": self.profile, "matches": self.matches}

    @cached_property
    def match_formset(self):
        count = len(self.matches)
        formset_class = formset_factory(
            MatchRowForm, extra=0, max_num=count, absolute_max=count, validate_max=True
        )
        return formset_class(
            self.request.POST if self.request.method == "POST" else None,
            prefix="matches",
            initial=[
                {"match_id": m.pk, "validation_status": m.validation_status, "notes": m.notes}
                for m in self.matches
            ],
        )

    @cached_property
    def bulk_form(self):
        return BulkValidationForm(
            self.request.POST if self.request.method == "POST" else None,
            prefix="bulk",
        )

    def get_context_data(self, **kwargs):
        rows = list(zip(self.matches, self.match_formset.forms))
        for match, row in rows:
            attribute = match.attribute.get_kind_display()
            for field in row.visible_fields():
                field.field.widget.attrs["aria-label"] = f"{field.label} — {attribute}"
        return super().get_context_data(
            match_formset=self.match_formset,
            match_rows=rows,
            resource_matches=self.matches,
            bulk_form=self.bulk_form,
            **kwargs,
        )

    def save_matches(self, form):
        valid_rows = self.match_formset.is_valid()
        valid_bulk = self.bulk_form.is_valid()
        if not (valid_rows and valid_bulk):
            return self.form_invalid(form)
        rows = [row.cleaned_data for row in self.match_formset.forms]
        if [row.get("match_id") for row in rows] != [m.pk for m in self.matches]:
            raise ValidationError("The match selection has changed. Reload the page before saving.")
        created, removed, updated = update_resource_matches(
            profile=self.profile, resource_id=self.object.pk,
            **form.cleaned_data,
            rows={row["match_id"]: row for row in rows},
            bulk_status=self.bulk_form.cleaned_data["status"],
            bulk_all=self.bulk_form.cleaned_data["all_matches"],
        )
        messages.success(
            self.request, f"Matches saved: {created} added, {removed} removed, {updated} updated."
        )
        return redirect("oblivio:resource-edit", pk=self.object.pk)


class MatchCreateView(MatchWriteMixin, LoginRequiredMixin, FormPageMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    form_class = MatchCreateForm
    page_heading = "Add matches"
    submit_label = "Add matches"
    cancel_url = success_url = reverse_lazy("oblivio:match-list")

    @cached_property
    def profile(self):
        return get_current_profile(self.request.user)

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"profile": self.profile}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.profile is None:
            context.update(
                form_notice="Create your profile before adding matches.",
                form_notice_url=reverse_lazy("oblivio:profile"),
                form_notice_link="Create profile",
            )
        elif not context["form"].fields["attributes"].queryset.exists():
            context.update(
                form_notice="Add or activate at least one personal data attribute before adding matches.",
                form_notice_url=reverse_lazy("oblivio:profile"),
                form_notice_link="Manage attributes",
            )
        return context

    def save_matches(self, form):
        if self.profile is None:
            raise ValidationError("Create your profile before adding matches.")
        created, existing = create_matches(profile=self.profile, **form.cleaned_data)
        messages.success(self.request, f"Matches created: {created}. Already existing: {existing}.")
        return redirect(self.get_success_url())
