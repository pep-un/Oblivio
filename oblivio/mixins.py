from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured


class OwnerScopedQuerySetMixin(LoginRequiredMixin):
    """Filter a view's queryset using an explicitly declared owner-ID lookup."""

    owner_lookup = None

    def get_queryset(self):
        if not self.owner_lookup:
            raise ImproperlyConfigured("Set owner_lookup to the user ID field or relation.")

        queryset = super().get_queryset()
        if not self.request.user.is_authenticated:
            return queryset.none()

        return queryset.filter(**{self.owner_lookup: self.request.user.pk})


class FormPageMixin:
    """Supply presentation defaults to the shared form and confirmation widget."""

    template_name = "widgets/form.html"
    page_heading = ""
    page_title = None
    submit_label = "Save"
    cancel_url = None
    heading_compact = False
