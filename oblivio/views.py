from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.http import Http404, HttpResponseNotAllowed
from django.urls import reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import CreateView, DeleteView, FormView, TemplateView, UpdateView

from .forms import ProfileAttributeForm, ProfileForm
from .mixins import OwnerScopedQuerySetMixin
from .models import Profile, ProfileAttribute


class FoundationView(LoginRequiredMixin, TemplateView):
    template_name = "foundation.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            source_url=settings.OBLIVIO_SOURCE_URL, **kwargs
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


class ProfileView(LoginRequiredMixin, FormView):
    http_method_names = ["get", "post", "head", "options"]
    template_name = "profile.html"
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
        attributes = sorted(
            self.profile.attributes.all(),
            key=lambda attribute: (
                attribute.get_kind_display().casefold(),
                not attribute.active,
                attribute.value.casefold(),
                attribute.pk,
            ),
        ) if self.profile else []
        return super().get_context_data(profile=self.profile, attributes=attributes, **kwargs)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if self.profile is not None:
            return HttpResponseNotAllowed(["GET", "HEAD", "OPTIONS"])
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    http_method_names = ["get", "post", "head", "options"]
    model = Profile
    form_class = ProfileForm
    template_name = "profile_form.html"
    success_url = reverse_lazy("oblivio:profile")

    def get_object(self, queryset=None):
        return require_current_profile(self.request.user)


class ProfileDeleteView(LoginRequiredMixin, DeleteView):
    http_method_names = ["get", "post", "head", "options"]
    model = Profile
    template_name = "profile_confirm_delete.html"
    success_url = reverse_lazy("oblivio:profile")

    def get_object(self, queryset=None):
        return require_current_profile(self.request.user)


class ProfileAttributeCreateView(LoginRequiredMixin, CreateView):
    http_method_names = ["get", "post", "head", "options"]
    model = ProfileAttribute
    form_class = ProfileAttributeForm
    template_name = "profile_attribute_form.html"
    success_url = reverse_lazy("oblivio:profile")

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
    success_url = reverse_lazy("oblivio:profile")

    def get_queryset(self):
        return super().get_queryset().filter(
            profile=require_current_profile(self.request.user)
        )


class ProfileAttributeUpdateView(ProfileAttributeObjectMixin, UpdateView):
    form_class = ProfileAttributeForm
    template_name = "profile_attribute_form.html"

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class ProfileAttributeDeleteView(ProfileAttributeObjectMixin, DeleteView):
    template_name = "profile_attribute_confirm_delete.html"
