from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404, HttpResponseNotAllowed
from django.urls import reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import CreateView, DeleteView, FormView, TemplateView, UpdateView

from .filters import ProfileAttributeFilter
from .forms import ProfileAttributeForm, ProfileForm
from .mixins import FormPageMixin, OwnerScopedQuerySetMixin
from .models import Profile, ProfileAttribute
from .tables import ProfileAttributeTable


class FoundationView(LoginRequiredMixin, TemplateView):
    template_name = "main.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            content_template="pages/foundation.html",
            source_url=settings.OBLIVIO_SOURCE_URL,
            **kwargs,
        )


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
                f"Delete “{self.object.display_name}” and all its personal information? "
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
                "This cannot be undone."
            ),
            **kwargs,
        )
