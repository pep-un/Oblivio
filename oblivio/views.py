from django.conf import settings
from django.views.generic import TemplateView


class FoundationView(TemplateView):
    template_name = "foundation.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            source_url=settings.OBLIVIO_SOURCE_URL, **kwargs
        )
