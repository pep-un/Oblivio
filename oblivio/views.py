from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Case as CaseExpression
from django.db.models import Func, Prefetch, Value, When
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.functional import cached_property
from django.views.generic import (
    DeleteView,
    DetailView,
    FormView,
    RedirectView,
    TemplateView,
    UpdateView,
)
from django_filters.views import FilterView

from .correspondence import eligible_matches, render_draft
from .filters import MatchFilter, ProfileAttributeFilter
from .forms import (
    CaseActionForm,
    CaseForm,
    CorrespondenceForm,
    MatchCreateForm,
    MatchEditForm,
    MatchQuickValidationForm,
    MatchResolutionForm,
    MatchRevisionForm,
    ProfileAttributeForm,
    ResourceEditForm,
)
from .models import Case, Event, Match, Profile, ProfileAttribute
from .tables import CaseTable, ProfileAttributeTable


class FormPageMixin:
    http_method_names = ["get", "post", "head", "options"]
    template_name = "widgets/form.html"
    submit_label = "Save"


class FoundationView(LoginRequiredMixin, RedirectView):
    http_method_names = ["get", "head", "options"]
    pattern_name = "oblivio:match-list"


class ProfileAccessMixin(LoginRequiredMixin):
    require_profile = True

    @cached_property
    def profile(self):
        profiles = list(self.request.user.profiles.all()[:2])
        if len(profiles) > 1 or (self.require_profile and not profiles):
            raise Http404("Current profile unavailable.")
        return profiles[0] if profiles else None


class ProfileFormMixin(ProfileAccessMixin, FormPageMixin):
    cancel_url = success_url = reverse_lazy("oblivio:profile")

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if not self.require_profile and self.profile:
            return HttpResponseNotAllowed(["GET", "HEAD", "OPTIONS"])
        return super().post(request, *args, **kwargs)

    def get_object(self, queryset=None):
        if "pk" in self.kwargs:
            return get_object_or_404(self.profile.attributes, pk=self.kwargs["pk"])
        return self.profile or Profile(owner=self.request.user)


class ProfileView(ProfileFormMixin, UpdateView):
    fields = ["display_name"]
    page_heading = "Edit profile name"
    heading_compact = True

    def get(self, request, **kwargs):
        if self.require_profile or not self.profile:
            return super().get(request, **kwargs)
        filters = ProfileAttributeFilter(request.GET or None, queryset=self.profile.attributes.all())
        kind = CaseExpression(*(When(kind=k, then=Value(label)) for k, label in ProfileAttribute.Kind.choices))
        attributes = filters.qs.order_by(kind, "-active", Func("value", function="oblivio_casefold"), "pk")
        table = ProfileAttributeTable([] if filters.errors else attributes)
        table.paginator = Paginator(table.rows, 50)
        table.page = table.paginator.get_page(request.GET.get("page"))
        if filters.has_filters:
            table.empty_text = "No attributes match these filters."
        return render(request, "pages/profile.html", dict(profile=self.profile, attribute_filter=filters, attributes_table=table))


class AttributeView(ProfileFormMixin, UpdateView):
    form_class = ProfileAttributeForm
    extra_context = {"fields_template": "widgets/attribute_fields.html", "custom_fields": "label,active"}
    page_title = "Personal information"
    page_heading = "Edit attribute"

    def get_object(self, queryset=None):
        return super().get_object() if "pk" in self.kwargs else ProfileAttribute(profile=self.profile)


class ProfileDeleteView(ProfileFormMixin, DeleteView):
    template_name = "pages/confirm_delete.html"
    delete_label = "Delete profile"


class MatchQuerySetMixin(ProfileAccessMixin):
    require_profile = False

    def get_queryset(self):
        return Match.objects.for_profile(self.profile).order_by("-created_at", "-pk")


def build_resource_group(resource, matches):
    rows = list(matches)
    cases = {row.case_id: row.case for row in rows if row.case_id}
    return {
        "resource": resource,
        "matches": rows,
        "review_count": sum(row.is_discovered for row in rows),
        "positive_count": sum(
            row.validation_status == Match.ValidationStatus.CONFIRMED_POSITIVE and not row.is_resolved
            for row in rows
        ),
        "removed_count": sum(row.is_resolved for row in rows),
        "negative_count": sum(
            row.validation_status == Match.ValidationStatus.CONFIRMED_NEGATIVE for row in rows
        ),
        "cases": list(cases.values()),
        "unassigned_count": sum(row.case_id is None for row in rows),
        "new_case_match": next((row for row in rows if row.case_id is None), None),
    }


class MatchListView(MatchQuerySetMixin, FilterView):
    template_name = "pages/matches.html"
    filterset_class = MatchFilter
    resources_per_page = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if not self.profile:
            context.update(
                resource_groups=[], page=Paginator([], self.resources_per_page).get_page(1), match_count=0,
            )
            return context

        visible_ids = self.object_list.values("pk")
        matches = self.object_list.select_related("resource", "attribute", "case").order_by(
            "resource_id", "attribute__kind", "attribute__value", "pk",
        )
        resources = self.profile.resources.filter(matches__in=visible_ids).distinct().order_by("-updated_at", "-pk")
        resources = resources.prefetch_related(Prefetch("matches", queryset=matches, to_attr="filtered_matches"))
        page = Paginator(resources, self.resources_per_page).get_page(self.request.GET.get("page"))
        groups = []
        for resource in page:
            groups.append(build_resource_group(resource, resource.filtered_matches))
        context.update(resource_groups=groups, page=page, match_count=self.object_list.count())
        return context


class MatchDetailView(ProfileAccessMixin, DetailView):
    template_name = "pages/match_detail.html"

    def get_object(self, queryset=None):
        return get_object_or_404(Match.objects.for_profile(self.profile), pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        return super().get_context_data(match=self.object, detail_origin=self.object.pk, **kwargs)


class ResourceDetailView(ProfileAccessMixin, DetailView):
    template_name = "pages/resource_detail.html"

    def get_object(self, queryset=None):
        return get_object_or_404(self.profile.resources, pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        matches = self.object.matches.for_profile(self.profile).order_by(
            "attribute__kind", "attribute__value", "pk",
        )
        page = Paginator(matches, 50).get_page(self.request.GET.get("page"))
        return super().get_context_data(
            resource=self.object, resource_matches=page, page=page, detail_origin="resource", **kwargs,
        )


class MatchWriteMixin(FormPageMixin):
    def form_valid(self, form):
        try:
            message = self.save_matches(form)
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, "Matches could not be saved. No changes were made.")
        except OperationalError as error:
            if "locked" not in str(error).lower():
                raise
            form.add_error(None, "The database is busy. Please try again.")
        else:
            messages.success(self.request, message)
            return redirect(self.get_success_url())
        return self.form_invalid(form)


class MatchEditView(MatchWriteMixin, MatchQuerySetMixin, UpdateView):
    template_name = "pages/match_edit.html"
    form_class = MatchEditForm

    def get_initial(self):
        return {
            "revision": self.object.revision,
            "validation_status": self.object.validation_status,
            "notes": self.object.notes,
        }

    def save_matches(self, form):
        data = form.cleaned_data
        self.object.update_review(
            profile=self.profile, revision=data["revision"], status=data["validation_status"], notes=data["notes"],
        )
        return "Match updated."

    def get_success_url(self):
        return self.object.get_absolute_url()


class MatchValidationView(MatchWriteMixin, MatchQuerySetMixin, UpdateView):
    http_method_names = ["post", "options"]
    form_class = MatchQuickValidationForm

    def save_matches(self, form):
        data = form.cleaned_data
        self.object.confirm(profile=self.profile, revision=data["revision"], status=data["validation_status"])
        return "Match validation updated."

    def form_invalid(self, form):
        errors = form.non_field_errors()
        messages.error(self.request, errors[0] if errors else "Invalid validation request. Reload the page before continuing.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        params = self.request.GET
        origin = self.request.POST.get("detail")
        if origin:
            page = {key: params[key] for key in ("page", "matches_page") if key in params}
            if origin.startswith("case-"):
                case_id = origin.removeprefix("case-")
                if (
                    case_id.isascii() and case_id.isdecimal() and len(case_id) <= 18
                    and self.object.case_id == int(case_id)
                ):
                    return reverse("oblivio:case-detail", args=[case_id], query=page)
            if origin.isascii() and origin.isdecimal() and len(origin) <= 18:
                return reverse("oblivio:match-detail", args=[origin], query=page)
            return reverse("oblivio:resource-detail", args=[self.object.resource_id], query=page)
        query = {key: params[key] for key in (*MatchFilter.base_filters, "page") if key in params}
        return reverse("oblivio:match-list", query=query)


class MatchResolutionView(MatchWriteMixin, MatchQuerySetMixin, UpdateView):
    template_name = "pages/match_resolution.html"
    form_class = MatchResolutionForm
    heading_compact = True

    def get_queryset(self):
        return super().get_queryset().filter(validation_status=Match.ValidationStatus.CONFIRMED_POSITIVE)

    def get_initial(self):
        action = self.object.resolution_action
        self.page_heading = "Reopen match" if action == "reopen" else "Mark match removed"
        self.submit_label = dict(self.form_class.base_fields["action"].choices)[action]
        return {"action": action, "revision": self.object.revision}

    def save_matches(self, form):
        self.object.update_resolution(profile=self.profile, **form.cleaned_data)
        return "Match resolution updated."


class MatchDeleteView(MatchWriteMixin, MatchQuerySetMixin, DeleteView):
    template_name = "pages/confirm_delete.html"
    form_class = MatchRevisionForm
    delete_label = "Delete match"
    success_url = reverse_lazy("oblivio:match-list")

    def get_initial(self):
        return {"revision": self.object.revision}

    def save_matches(self, form):
        self.object.delete_reviewed(profile=self.profile, **form.cleaned_data)
        return "Match deleted."


class ResourceEditView(MatchWriteMixin, ProfileAccessMixin, UpdateView):
    template_name = "pages/resource_edit.html"
    form_class = ResourceEditForm

    def get_form_kwargs(self):
        return super().get_form_kwargs() | {"page": self.request.GET.get("page")}

    def get_queryset(self):
        # Exclude an entire resource if even one linked attribute belongs elsewhere.
        inconsistent = Match.objects.exclude(attribute__profile=self.profile)
        return self.profile.resources.select_related("profile").exclude(matches__in=inconsistent)

    def get_success_url(self):
        return self.request.get_full_path()

    def save_matches(self, form):
        rows = {row["id"]: row for row in form.rows.cleaned_data}
        counts = self.object.update_matches(visible=form.visible, rows=rows, **form.cleaned_data)
        return "Matches saved: %s added, %s removed, %s updated." % counts


class MatchCreateView(MatchWriteMixin, ProfileAccessMixin, FormView):
    require_profile = False
    form_class = MatchCreateForm
    extra_context = {"fields_template": "widgets/match_creation_fields.html", "custom_fields": "attributes"}
    page_heading = submit_label = "Add matches"
    cancel_url = success_url = reverse_lazy("oblivio:match-list")

    def get_form_kwargs(self):
        initial = {"url": get_object_or_404(self.profile.resources, **self.kwargs).url} if self.kwargs else {}
        return super().get_form_kwargs() | dict(initial=initial, profile=self.profile, page=self.request.GET.get("page"))

    def save_matches(self, form):
        created, existing = self.profile.create_matches(**form.cleaned_data)
        if "continue" in self.request.POST and form.page.has_next():
            pk = get_object_or_404(self.profile.resources, url=form.instance.url).pk
            self.success_url = reverse("oblivio:match-continue", args=[pk], query={"page": form.page.next_page_number()})
        return f"Matches created: {created}. Already existing: {existing}."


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
        matches = self.case.matches.for_profile(self.profile).select_related("case").order_by("pk")
        match_page = Paginator(matches, 50).get_page(self.request.GET.get("matches_page"))
        grouped = {}
        for match in match_page:
            group = grouped.setdefault(
                match.resource_id, {"resource": match.resource, "matches": []},
            )
            group["matches"].append(match)
        resource_groups = [
            build_resource_group(group["resource"], group["matches"])
            for group in grouped.values()
        ]
        return super().get_context_data(
            case=self.case,
            matches=match_page,
            resource_groups=resource_groups,
            detail_origin=f"case-{self.case.pk}",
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


class CaseCorrespondence(CaseScope, FormPageMixin, FormView):
    form_class = CorrespondenceForm
    template_name = "pages/correspondence.html"
    page_heading = "Correspondence"
    submit_label = "Preview draft"

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            case=self.case, has_eligible=eligible_matches(self.case).exists(), **kwargs,
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs() | {"case": self.case}
        if self.request.method == "GET":
            original = self.case.events.filter(event_type=Event.Type.REQUEST).order_by("occurred_at").first()
            if original:
                kwargs["initial"] = {"request_date": original.occurred_at.date()}
        return kwargs

    def form_valid(self, form):
        kind = form.cleaned_data["kind"]
        try:
            subject, body = render_draft(
                self.case, form.cleaned_data["matches"],
                kind=kind, request_date=form.cleaned_data["request_date"],
                language=form.cleaned_data["language"] or "en",
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        sent_event_type = Event.Type.REQUEST.value if kind == "request" else Event.Type.REMINDER.value
        return self.render_to_response(self.get_context_data(
            form=form, subject=subject, body=body, sent_event_type=sent_event_type,
        ))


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
