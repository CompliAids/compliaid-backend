"""Server-rendered development workflow using the assessment services."""
import json

from django import forms
from django.core import signing
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from . import models, reports, service
from .db import queries
from .evidence import LIMIT, Invalid


class UploadForm(forms.Form):
    entity = forms.CharField(label="Company legal name", max_length=300)
    application = forms.CharField(label="Application or system", max_length=300)
    environment = forms.CharField(max_length=300, initial="production")
    start = forms.DateField(label="Period start", widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label="Period end", widget=forms.DateInput(attrs={"type": "date"}))
    document = forms.FileField(widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.txt,.csv,.json"}))

    def clean_document(self):
        file = self.cleaned_data["document"]
        if not 0 < file.size <= LIMIT:
            raise forms.ValidationError("Choose a document between 1 byte and 5 MiB.")
        return file

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            self.add_error("end", "Period end must follow period start.")
        return data


def get_case(request, cid):
    try:
        return service.get_case(queries, request.principal, cid)
    except service.Missing as exc:
        raise Http404 from exc


@csrf_protect
@require_http_methods(["GET", "POST"])
def index(request):
    form = UploadForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                data = form.cleaned_data
                scope = {k: str(data[k]) for k in ("entity","application","environment","start","end")}
                cid = service.create_case(queries, request.principal, scope)["id"]
                case = service.get_case(queries, request.principal, cid)
                file = data["document"]
                upload = service.upload(queries, request.principal, case, file.name, file.read())
                if upload["status"] == "rejected":
                    raise Invalid(upload["issue"])
                models.AccessEvent.objects.create(workspace=request.principal["workspace"],
                    actor=request.principal["actor"], case_id=cid, resource=upload["id"], operation="upload")
            return redirect("workspace-detail", case_id=cid)
        except (ValueError, service.Conflict, RequestDataTooBig) as exc:
            form.add_error(None, str(exc))
    cases = models.Assessment.objects.filter(workspace=request.principal["workspace"]).order_by("entity","id")
    return render(request, "backend/upload.html", {"form": form, "cases": cases})


def review_context(db, case, user, reopen=False):
    draft = reports.evaluate(db, user, case, {})
    if draft["run_id"] and reopen:
        candidates = service.candidates(db, case)
        confirmation = service.latest_confirmation(db, case["id"])
        draft = {**draft, "run_id": None, "fact_proposals": candidates["proposals"],
                 "import_issues": candidates["issues"], "confirmation_input": {
                     "versions": [v["id"] for v in service.versions(db,case["id"])],
                     "base_revision": confirmation["rev"], "facts": candidates["facts"]}}
    if draft["run_id"]:
        return draft, [], None
    entries = [{"index": i, "value": json.dumps(p["fact"], indent=2), "proposal": p}
               for i,p in enumerate(draft["fact_proposals"])]
    token = signing.dumps(draft["confirmation_input"], salt="evidence-review", compress=True)
    return draft, entries, token


@csrf_protect
@require_http_methods(["GET", "POST"])
def detail(request, case_id):
    case = get_case(request, case_id)
    error = None
    entries = []
    if request.method == "POST":
        try:
            payload = signing.loads(request.POST.get("review", ""), salt="evidence-review", max_age=86400)
            facts = []
            for index, original in enumerate(payload["facts"]):
                value = request.POST.get("fact_"+str(index), json.dumps(original))
                entries.append({"index": index, "value": value})
                if str(index) in request.POST.getlist("accept"):
                    fact = json.loads(value)
                    # Review edits may change the values, while keeping the proposal's source.
                    if not isinstance(fact,dict) or any(fact.get(k) != original[k] for k in ("version","locator")):
                        raise Invalid("Keep each proposal linked to its original evidence version and locator.")
                    facts.append(fact)
            if not request.POST.get("confirmed"):
                raise Invalid("Confirm that you reviewed the selected facts and their scope.")
            payload["facts"] = facts
            with transaction.atomic():
                result = reports.evaluate(queries, request.principal, case, payload)
                models.AccessEvent.objects.create(workspace=request.principal["workspace"],
                    actor=request.principal["actor"], case_id=case_id, resource=result["run_id"], operation="evaluate")
            return redirect("workspace-result", case_id=case_id, rid=result["run_id"])
        except (ValueError, signing.BadSignature, service.Conflict, PermissionError) as exc:
            error = str(exc)
    try:
        draft, current_entries, token = review_context(queries, case, request.principal,
                                                      request.GET.get("review") == "1" or bool(error))
    except (ValueError, service.Conflict) as exc:
        return render(request, "backend/review.html", {"case":case,"error":str(exc)})
    if draft["run_id"] and not error:
        return redirect("workspace-result", case_id=case_id, rid=draft["run_id"])
    if error:
        for old, entry in zip(entries,current_entries):
            entry["value"] = old["value"]
    return render(request, "backend/review.html",
                  {"case":case,"draft":draft,"entries":current_entries,"review_token":token,"error":error})


@require_http_methods(["GET"])
def result(request, case_id, rid):
    case = get_case(request, case_id)
    try:
        report = reports.report(queries, service.read_run(queries, case, rid), rid)
    except service.Missing as exc:
        raise Http404 from exc
    return render(request, "backend/result.html", {"case":case,"report":report})
