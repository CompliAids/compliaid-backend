"""HTTP views for the library, evidence vault and assessment workflow."""
import json
from contextlib import nullcontext
from functools import wraps

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import HttpResponse, JsonResponse

from . import library, models, reports, service, rules, control_registry as registry
from .db import queries
from .evidence import Invalid, LIMIT
from .home import workspace_page


def document(request):
    try:
        value = json.loads(request.body)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise Invalid("Expected a JSON object") from exc
    if not isinstance(value, dict):
        raise Invalid("Expected a JSON object")
    return value


def api(*methods, audit=False):
    def decorate(view):
        @wraps(view)
        def serve(request, *args, **kwargs):
            if request.method not in methods:
                response = JsonResponse({"error": "Method not allowed"}, status=405)
                response["Allow"] = ", ".join(methods)
                return response
            try:
                if int(request.META.get("CONTENT_LENGTH") or 0) > LIMIT:
                    raise RequestDataTooBig()
                with transaction.atomic() if request.method != "GET" else nullcontext():
                    from .lifecycle import guard
                    guard(request)
                    params = kwargs.copy()
                    case_id = params.pop("case_id", None)
                    if case_id:
                        params["case"] = service.get_case(queries, request.principal, case_id)
                    result = view(request, *args, **params)
                    from .delegation import revalidate
                    revalidate()
                    from . import security
                    if getattr(request,"sensitive_action",None):
                        security.queue_audit(request,"sensitive_action","success" if not isinstance(result,HttpResponse) or result.status_code<400 else "denied",
                            subject=kwargs.get("uid"),
                            workspace=request.principal.get("workspace") if getattr(request,"principal",None) else kwargs.get("wid"),
                            metadata=dict(action=request.sensitive_action,status=result.status_code if isinstance(result,HttpResponse) else 200))
                        request.sensitive_audited=True
                    security.flush_audit(request)
                    if audit:
                        if case_id is None and request.method == "POST":
                            case_id = result["id"]
                        models.AccessEvent.objects.create(
                            workspace=request.principal["workspace"], actor=request.principal["actor"],
                            case_id=case_id, resource=request.path.partition(str(case_id) + "/")[2].strip("/") or "assessment",
                            operation=request.method)
                if isinstance(result, HttpResponse):
                    return result
                return JsonResponse(result, safe=isinstance(result, dict))
            except RequestDataTooBig:
                return JsonResponse({"error": "Request exceeds 5 MiB"}, status=413)
            except (ValueError, service.Missing, service.Gone, service.Conflict, PermissionError) as exc:
                code = {service.Missing: 404, service.Gone: 410, service.Conflict: 409, PermissionError: 403}.get(type(exc), 400)
                return JsonResponse({"error": str(exc)}, status=code)
        return serve
    return decorate


def attachment(body):
    response = HttpResponse(body, content_type="application/octet-stream")
    response["Content-Disposition"] = "attachment"
    return response


def not_found(request, exception=None):
    return JsonResponse({"error": "Resource unavailable"}, status=404)


def bad_request(request, exception=None):
    return JsonResponse({"error": "Invalid request"}, status=400)


@api("GET")
def home(request):
    if not settings.LOCAL_DEV:
        raise service.Missing("Unknown route")
    response = HttpResponse(workspace_page(queries, request.principal, request.GET.get("q", "")))
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
    return response


@api("GET")
def search(request):
    return library.search(queries, request.GET.get("q", ""))


@api("GET")
def controls(request):
    return control_catalogue()


def control_catalogue():
    from .privacy_sources import SOURCES
    from .catalogue_contracts import REQUIREMENTS, BOUNDARIES, FACTS, FOCUS, PRIMARY
    def contract(control,key):
        kinds=('catalogue_scope','catalogue_population',PRIMARY[control],*FOCUS[key])
        result={kind:{'fields':list(registry.fields_for(control,kind)),'integer_fields':list(FACTS[kind]['ints']),
            'choices':{k:sorted(v) for k,v in FACTS[kind]['choices'].items()}} for kind in kinds}
        if key=='communications_backup':
            from . import continuity_rules as cr
            result.update({kind:{'fields':list(registry.fields_for(control,kind)),'integer_fields':list(cr.COUNTS.get(kind,())),
                'choices':{k:sorted(v) for k,v in cr.CHOICES.items() if k in registry.fields_for(control,kind)}} for kind in cr.COMMON|cr.BACKUP})
        return result
    return [{**row, "execution_supported":row["id"] in registry.SUPPORTED,
             "requires_reviewed_publication":row["id"] in SOURCES,
             **({"requirement_keys":list(REQUIREMENTS[row['id']]),"requires_independent_human_review":True,
                 "review_acknowledgement":"acknowledge_catalogue_review","source_boundary":BOUNDARIES[row['id']],
                 "requirement_source_candidates":{key:sorted(registry.MODULES[row['id']].requirement_sources(row['id'],key)) for key in REQUIREMENTS[row['id']]},
                 "evidence_contracts":{key:contract(row['id'],key) for key in REQUIREMENTS[row['id']]}}
                if row['id'] in REQUIREMENTS else {}),
             **({"requirement_keys":["privacy_readiness","privacy_exercise","privacy_notification"],"requires_approved_response_plan":True,"requires_independent_human_review":True} if row["id"]=="C11" else {}),
             **({"requirement_keys":["processor_contract","processor_review"],"requires_approved_processing_register":True,"requires_independent_human_review":True} if row["id"]=="C04" else {}),
             **({"requirement_keys":["dpia_screening","dpia_assessment","dpia_risk"],"requires_approved_processing_register":True,"requires_independent_human_review":True} if row["id"]=="C03" else {}),
             **({"requirement_keys":["processing_records","retention_schedule","retention_disposal"],"requires_approved_processing_register":True} if row["id"]=="C02" else {}),
             "rule_version":rules.version(row["id"]) if row["id"] in registry.SUPPORTED else None}
            for row in models.Control.objects.order_by("id").values()]


@api("GET")
def editions(request):
    return list(models.Edition.objects.order_by("title", "hash").values("hash","title","ids","format","quality"))


@api("GET")
def edition(request, sha):
    meta = models.Edition.objects.filter(pk=sha).values("hash","title","ids","format","quality").first()
    if meta is None:
        raise service.Missing("Library resource unavailable")
    return {**meta,
            "passages": list(models.Passage.objects.filter(edition_id=sha).order_by("page","locator").values("id","locator","page","quality")),
            "retrievals": list(models.Retrieval.objects.filter(hash=sha).order_by("date").values())}


@api("GET")
def original_edition(request, sha):
    body = models.Edition.objects.filter(pk=sha).values_list("original", flat=True).first()
    if body is None:
        raise service.Missing("Library resource unavailable")
    return attachment(body)


@api("GET")
def retrievals(request):
    return list(models.Retrieval.objects.order_by("url","date").values())


@api("GET")
def history(request, series):
    if "as_of" in request.GET:
        return {"revision": library.as_of(queries, series, request.GET["as_of"])}
    return [dict(r) for r in queries.execute("SELECT * FROM provision_history WHERE series=? ORDER BY start_date",(series,))]


@api("GET")
def passage(request, sha, locator):
    row = queries.execute("SELECT * FROM passage WHERE id=?", (sha+"/"+locator,)).fetchone()
    if row is None:
        raise service.Missing("Library resource unavailable")
    return dict(row)


@api("GET","POST",audit=True)
def assessments(request):
    if request.method == "POST":
        return service.create_case(queries, request.principal, document(request))
    from .delegation import cases_allowed
    from .shared_evidence import dependencies
    from .audit_cycles import filter_ids
    cycle_ids = filter_ids(request, "assessment")
    cycle_ids = set(cycle_ids) if cycle_ids is not None else None
    return [dict(row) for row in queries.execute(
        "SELECT * FROM assessment WHERE workspace=? ORDER BY rowid", (request.principal["workspace"],))
        if (cycle_ids is None or row["id"] in cycle_ids) and cases_allowed(dependencies(row["id"]))]


@api("GET",audit=True)
def assessment(request, case):
    return case


@api("GET","POST",audit=True)
def evidence(request, case):
    if request.method == "POST":
        return service.upload(queries, request.principal, case, request.GET.get("filename",""), request.body)
    return service.versions(queries, case["id"])


@api("GET",audit=True)
def evidence_history(request, case):
    from .shared_evidence import versions_for_case
    result=[]
    for row in versions_for_case(case["id"],historical=True).order_by("filename","seq","pk").values(
            "id","filename","seq","digest","status","issue","actor","created","case_id"):
        source=row.pop("case_id")
        if source!=case["id"]: row["source_assessment_id"]=source
        result.append(row)
    return result


@api("GET",audit=True)
def evidence_version(request, case, eid, original=False):
    item = service.get_version(queries, case, eid, raw=original)
    if not original:
        return item
    response = attachment(item)
    response["Content-Disposition"] = 'attachment; filename="evidence-'+service.digest(eid.encode())+'.bin"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-SHA256"] = service.digest(item)
    return response


@api("GET",audit=True)
def audit_log(request, case):
    from .delegation import current,permitted
    if current(): permitted("audit.read","assessments.read","evidence.read")
    else: service.require_reviewer(request.principal)
    return list(models.AccessEvent.objects.filter(workspace=request.principal["workspace"],case_id=case["id"]).order_by("id").values(
        "actor","resource","operation","created"))


@api("GET","PUT",audit=True)
def facts(request, case):
    if request.method == "PUT":
        return service.confirm(queries, request.principal, case, document(request))
    row = service.latest_confirmation(queries, case["id"])
    if row is None:
        return {"revision":0,"facts":[],"versions":[]}
    return {"revision":row["rev"],"facts":json.loads(row["facts"]),"versions":json.loads(row["versions"])}


@api("GET",audit=True)
def candidates(request, case):
    return service.candidates(queries, case)


@api("POST",audit=True)
def evaluate(request, case):
    return reports.evaluate(queries, request.principal, case, document(request) if request.body else {})


@api("GET","POST",audit=True)
def runs(request, case):
    if request.method == "POST":
        return service.assess(queries, request.principal, case)
    return [dict(r) for r in queries.execute("SELECT id,created,actor FROM run WHERE case_id=? ORDER BY rowid",(case["id"],))]


@api("GET",audit=True)
def run(request, case, rid):
    result = service.read_run(queries, case, rid)
    from . import private_storage
    result["current_evidence_states"] = private_storage.evidence_states(case["id"], [v["id"] for v in result["evidence"]], case["workspace"])
    return result


@api("GET",audit=True)
def report(request, case, rid):
    return reports.report(queries, service.read_run(queries, case, rid), rid)


@api("POST",audit=True)
def review(request, case, rid):
    from .catalogue_contracts import REQUIREMENTS
    if case["control"] in ("C03","C04","C11")+tuple(REQUIREMENTS) and not request.user.is_authenticated:
        raise PermissionError("A named authenticated human must review these decisions")
    return service.review(queries, request.principal, case, rid, document(request))
