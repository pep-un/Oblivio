from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import DeleteView, DetailView, FormView, TemplateView

from .forms import CaseActionForm, CaseForm
from .models import Case
from .tables import CaseTable
from .views import FormPageMixin, ProfileAccessMixin


class CaseList(ProfileAccessMixin, TemplateView):
    require_profile = False
    template_name = "pages/cases.html"

    def get_context_data(self, **kwargs):
        rows = self.profile.cases.order_by("-updated_at", "-pk") if self.profile else Case.objects.none()
        table = CaseTable(rows)
        table.paginator = Paginator(table.rows, 25)
        table.page = table.paginator.get_page(self.request.GET.get("page"))
        return super().get_context_data(table=table, **kwargs)


class CaseScope(ProfileAccessMixin):
    @cached_property
    def case(self):
        if "pk" in self.kwargs:
            return get_object_or_404(self.profile.cases, pk=self.kwargs["pk"])
        return Case(profile=self.profile)

    @property
    def cancel_url(self):
        return self.case.get_absolute_url() if self.case.pk else reverse_lazy("oblivio:case-list")


class CaseDetail(CaseScope, DetailView):
    template_name = "pages/case_detail.html"

    def get_object(self, queryset=None):
        return self.case

    def get_context_data(self, **kwargs):
        matches = self.case.matches.for_profile(self.profile).order_by("pk")
        return super().get_context_data(
            case=self.case,
            matches=Paginator(matches, 50).get_page(self.request.GET.get("matches_page")),
            events=Paginator(self.case.events.all(), 30).get_page(self.request.GET.get("page")),
            **kwargs,
        )


class CaseOperation(CaseScope, FormPageMixin, FormView):
    def form_valid(self, form):
        try:
            return self.perform(form)
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "The case could not be saved. No changes were made.")
        except OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            form.add_error(None, "The database is busy. Please try again.")
        return self.form_invalid(form)


class CaseEdit(CaseOperation):
    form_class = CaseForm
    extra_context = {"fields_template": "widgets/case_match_fields.html", "custom_fields": "matches"}

    @property
    def page_heading(self):
        return "Edit case" if self.case.pk else "Create case"

    def get_form_kwargs(self):
        return super().get_form_kwargs() | dict(
            instance=self.case,
            page=self.request.GET.get("page") or self.request.POST.get("page"),
            initial_match=self.request.GET.get("match") or self.request.POST.get("match"),
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form_action"] = self.request.get_full_path()
        return context

    def perform(self, form):
        self.case.edit(visible=form.visible, **form.cleaned_data)
        return redirect(self.case)


class CaseAction(CaseOperation):
    form_class = CaseActionForm
    page_heading = "Record action"
    submit_label = "Add to timeline"

    def perform(self, form):
        self.case.add_action(**form.cleaned_data)
        return redirect(self.case)


class CaseResolution(CaseDetail):
    http_method_names = ["post", "options"]

    def post(self, request, **kwargs):
        self.object = self.case
        try:
            self.case.change_resolution(request.POST.get("action"))
        except ValidationError as error:
            return self.render_to_response(self.get_context_data(error=error.messages[0]), status=400)
        except IntegrityError:
            self.case.refresh_from_db()
            return self.render_to_response(self.get_context_data(error="The case could not be saved."), status=409)
        except OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            return self.render_to_response(self.get_context_data(error="The database is busy. Please try again."), status=409)
        return redirect(self.case)


class CaseDelete(CaseScope, FormPageMixin, DeleteView):
    delete_label = "Delete case"
    success_url = reverse_lazy("oblivio:case-list")

    def get_object(self, queryset=None):
        return self.case

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            confirmation_text=f"Delete “{self.case.title}” and its entire timeline, including private "
                              "comments? Matches will be detached and kept. This cannot be undone.",
            **kwargs,
        )

    def form_valid(self, form):
        try:
            with transaction.atomic():
                self.profile._lock()
                self.case.lock_for_update(self.profile.cases)
                return super().form_valid(form)
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "The case could not be deleted. No changes were made.")
        except OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            form.add_error(None, "The database is busy. Please try again.")
        return self.form_invalid(form)
