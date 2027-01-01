from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.http import Http404, HttpResponseNotAllowed
from django.urls import reverse, reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import CreateView, DeleteView, DetailView, FormView, RedirectView, UpdateView
from django_tables2 import SingleTableView

from .filters import ProfileAttributeFilter
from .forms import MatchCreateForm, MatchNoteForm, ProfileAttributeForm, ProfileForm
from .mixins import FormPageMixin, OwnerScopedQuerySetMixin
from .models import Match, Profile, ProfileAttribute
from .services import create_matches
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

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = Profile(owner=self.request.user)
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(profile=self.profile, page_compact=True, **kwargs)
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
            content_template="pages/profile.html",
            page_wide=True,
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
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = ProfileAttribute(
            profile=require_current_profile(self.request.user)
        )
        return kwargs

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
    template_name = "main.html"
    table_class = MatchTable

    def get_queryset(self):
        return super().get_queryset().order_by("-created_at", "-pk")

    def get_table(self, **kwargs):
        # Keep the page size fixed; django-tables2's default RequestConfig also
        # accepts an unbounded per_page query parameter.
        table = self.get_table_class()(data=self.get_table_data(), **kwargs)
        table.paginate(per_page=25)
        table.page = table.paginator.get_page(self.request.GET.get("page"))
        return table

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            content_template="pages/matches.html",
            page_title="Matches",
            page_wide=True,
            page_compact=True,
            profile=self.profile,
            source_url=settings.OBLIVIO_SOURCE_URL,
            **kwargs,
        )


class MatchDetailView(MatchQuerySetMixin, DetailView):
    template_name = "main.html"
    context_object_name = "match"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            content_template="pages/match_detail.html",
            page_title="Match details",
            page_compact=True,
            **kwargs,
        )


class MatchUpdateView(MatchQuerySetMixin, FormPageMixin, UpdateView):
    http_method_names = ["get", "post", "head", "options"]
    form_class = MatchNoteForm
    page_heading = "Edit match"
    heading_compact = True

    @property
    def cancel_url(self):
        return self.get_success_url()

    def get_success_url(self):
        return reverse("oblivio:match-detail", args=[self.object.pk])

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Match notes saved.")
        return response


class MatchCreateView(LoginRequiredMixin, FormPageMixin, FormView):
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

    def form_valid(self, form):
        if self.profile is None:
            form.add_error(None, "Create your profile before adding matches.")
            return self.form_invalid(form)
        try:
            created, existing = create_matches(
                profile=self.profile,
                url=form.cleaned_data["url"],
                attributes=form.cleaned_data["attributes"],
                notes=form.cleaned_data["notes"],
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        except IntegrityError:
            form.add_error(None, "Matches could not be saved. No changes were made.")
            return self.form_invalid(form)
        except OperationalError as error:
            # SQLite may abort a concurrent write rather than wait for a lock upgrade.
            if "locked" not in str(error).lower():
                raise
            form.add_error(None, "The database is busy. Please try again.")
            return self.form_invalid(form)
        messages.success(self.request, f"Matches created: {created}. Already existing: {existing}.")
        return super().form_valid(form)
