from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class FoundationView(LoginRequiredMixin, TemplateView):
    template_name = "foundation.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            source_url=settings.OBLIVIO_SOURCE_URL, **kwargs
        )
