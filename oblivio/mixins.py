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

    template_name = "main.html"
    page_heading = ""
    page_title = None
    submit_label = "Save"
    cancel_url = None
    heading_compact = False

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            content_template="widgets/form.html",
            page_title=self.page_title or self.page_heading,
            page_heading=self.page_heading,
            submit_label=self.submit_label,
            cancel_url=self.cancel_url,
            heading_compact=self.heading_compact,
            **kwargs,
        )
