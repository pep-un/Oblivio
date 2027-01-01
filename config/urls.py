from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, reverse_lazy

urlpatterns = [
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(
            template_name="main.html",
            extra_context={
                "content_template": "widgets/form.html",
                "page_title": "Log in",
                "page_heading": "Log in to Oblivio",
                "submit_label": "Log in",
                "form_action": reverse_lazy("login"),
                "source_url": settings.OBLIVIO_SOURCE_URL,
            },
        ),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
    path("", include("oblivio.urls")),
]
