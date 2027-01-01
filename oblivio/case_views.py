from django import forms
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.functional import cached_property
from django.views.generic import DeleteView, FormView, ListView, TemplateView
import django_tables2 as tables

from . import case_services as services
from .mixins import FormPageMixin
from .models import Case, Match
from .views import get_current_profile, require_current_profile


class MatchSelection(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return (f"#{obj.pk} · {obj.resource.url} · {obj.attribute.get_kind_display()} "
                f"({obj.attribute.value}) · {obj.get_validation_status_display()} "
                f"· {obj.get_removal_display()}")


class CaseForm(forms.ModelForm):
    revision = forms.CharField(required=False, widget=forms.HiddenInput)
    matches = MatchSelection(queryset=Match.objects.none(), required=False,
                             widget=forms.CheckboxSelectMultiple,
                             help_text="Uncheck a match to detach it without deleting it.")

    class Meta:
        model = Case
        fields = ["title", "description"]

    def __init__(self, *args, profile, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["matches"].queryset = services.available_matches(profile, self.instance.pk)
        if self.instance.pk:
            self.initial["matches"] = self.instance.matches.all()
            self.initial["revision"] = self.instance.updated_at.isoformat()


class ActionForm(forms.Form):
    event_type = forms.ChoiceField(choices=[(t.value, t.label) for t in services.MANUAL_TYPES])
    comment = forms.CharField(widget=forms.Textarea, required=False,
                              help_text="Required for comments. Add a new comment to correct an earlier entry.")
    occurred_at = forms.DateTimeField(
        required=False, widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
        help_text="Leave blank for now. Use the server's local time.",
    )


class CaseTable(tables.Table):
    row_header = "title"
    title = tables.Column(linkify=("oblivio:case-detail", [tables.A("pk")]))
    status = tables.Column(orderable=False)

    class Meta:
        model = Case
        fields = ("title", "status", "updated_at")
        template_name = "widgets/table.html"
        empty_text = "No cases yet."


class CaseList(LoginRequiredMixin, TemplateView):
    template_name = "main.html"

    def get_context_data(self, **kwargs):
        profile = get_current_profile(self.request.user)
        rows = profile.cases.order_by("-updated_at", "-pk") if profile else Case.objects.none()
        table = CaseTable(rows)
        tables.RequestConfig(self.request, paginate={"per_page": 25}).configure(table)
        return super().get_context_data(
            page_title="Cases", content_template="pages/cases.html", table=table, profile=profile,
        )


class ScopedCase(LoginRequiredMixin):
    @cached_property
    def profile(self):
        return require_current_profile(self.request.user)

    @cached_property
    def case(self):
        if "pk" in self.kwargs:
            return get_object_or_404(self.profile.cases, pk=self.kwargs["pk"])
        return None

    @property
    def cancel_url(self):
        if self.case:
            return reverse("oblivio:case-detail", args=[self.case.pk])
        return reverse("oblivio:case-list")


class CaseDetail(ScopedCase, ListView):
    template_name = "main.html"
    paginate_by = 30
    context_object_name = "events"

    def get_queryset(self):
        return self.case.events.all()

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            page_title=self.case.title, content_template="pages/case_detail.html",
            case=self.case, matches=self.case.matches.select_related("resource", "attribute").order_by("pk"),
            **kwargs,
        )


class CaseOperation(ScopedCase, FormPageMixin, FormView):
    def form_valid(self, form):
        try:
            return self.perform(form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error.messages)
            return self.form_invalid(form)


class CaseEdit(CaseOperation):
    form_class = CaseForm

    @property
    def page_heading(self):
        return "Edit case" if self.case else "Create case"

    def get_form_kwargs(self):
        return dict(super().get_form_kwargs(), profile=self.profile, instance=self.case)

    def perform(self, data):
        case = services.save_case(profile=self.profile, case_id=self.kwargs.get("pk"), **data)
        return redirect("oblivio:case-detail", case.pk)


class ActionCreate(CaseOperation):
    form_class = ActionForm
    page_heading = "Record action"
    submit_label = "Add to timeline"

    def perform(self, data):
        services.add_action(profile=self.profile, case_id=self.case.pk, **data)
        return redirect(self.cancel_url)


class CaseResolution(CaseDetail):
    http_method_names = ["post"]

    def post(self, request, **kwargs):
        try:
            services.change_resolution(profile=self.profile, case_id=self.case.pk,
                                       action=request.POST.get("action"))
        except ValidationError as error:
            self.object_list = self.get_queryset()
            return self.render_to_response(self.get_context_data(error=error.messages[0]), status=400)
        return redirect(self.cancel_url)


class CaseDelete(ScopedCase, FormPageMixin, DeleteView):
    page_heading = submit_label = "Delete case"

    def get_object(self, queryset=None):
        return self.case

    def get_success_url(self):
        return reverse("oblivio:case-list")

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            confirmation_text=f"Delete “{self.case.title}” and its entire timeline, including private "
                              "comments? Matches will be detached and kept. This cannot be undone.",
            **kwargs,
        )
