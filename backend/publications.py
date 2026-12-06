"""Immutable reviewed source packages. Publication is not a legal applicability decision."""
from uuid import UUID
from django.utils import timezone
from . import models, service, privacy_sources, security
from .accounts import account_api, verified
from .views import document
from .evidence import Invalid, iso_day, string
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES


def can_edit(user):
    return user.is_active and (user.is_staff or user.is_superuser) and (
        user.has_perm("backend.add_librarypublication") or user.has_perm("backend.change_librarypublication"))


def editor(request, permission=None):
    from .delegation import current
    if current(): raise PermissionError("Delegated customer access cannot administer the global library")
    verified(request.user)
    if not can_edit(request.user) or permission and not request.user.has_perm("backend."+permission):
        raise PermissionError("An explicitly authorised platform library editor/reviewer is required")
    device=security.device(request.user)
    if not device or not device.enabled or not security.recent(request):
        raise PermissionError("MFA and recent authentication required for library publication")


def lookup(value):
    try: identity=UUID(str(value))
    except (ValueError,TypeError,AttributeError) as exc: raise Invalid("Invalid publication ID") from exc
    row=models.LibraryPublication.objects.select_related("created_by").filter(pk=identity).first()
    if not row: raise service.Missing("Publication unavailable")
    return row


def status(row):
    actions=set(row.events.values_list("action",flat=True))
    return "withdrawn" if "withdrawn" in actions else "published" if "published" in actions else "returned" if "returned" in actions else "draft"


def intact(row):
    if service.digest(service.canonical(row.payload).encode())!=row.sha256:
        raise service.Conflict("Publication integrity check failed")


def eligible(identity, control, start, end):
    row=lookup(identity)
    intact(row)
    p=row.payload
    if status(row)!="published" or control not in p["controls"]:
        raise service.Conflict("Select a published source package for this control")
    if start<p["effective_from"] or p["effective_until"] and end>p["effective_until"]:
        raise service.Conflict("Assessment period is outside the reviewed publication; split or review the source mapping")
    # All new work rechecks the indexed source against the frozen transcription.
    for source in p["passages"].values():
        current=models.Passage.objects.filter(pk=source["id"]).first()
        if (not current or current.text!=source["text"] or len(''.join(c for c in current.text if c.isalpha()))<30 or current.edition_id!=source["edition_sha256"]
                or current.quality!="extracted" or current.edition.quality=="unverified"
                or service.digest(bytes(current.edition.original))!=source["edition_sha256"]):
            raise service.Conflict("Published source transcription changed; publish a reviewed replacement")
    return row


def serialise(row, full=False):
    result=dict(id=str(row.pk),status=status(row),sha256=row.sha256,created_by=row.created_by_id,created_at=row.created_at,
        controls=row.payload["controls"],effective_from=row.payload["effective_from"],effective_until=row.payload["effective_until"],
        legal_review="pending",history=list(row.events.order_by("id").values("action","actor_id","reason","created_at")))
    if full: result["payload"]=row.payload
    return result


def basis(identity,control,start,end,requirement_key=None):
    row=eligible(identity,control,start,end)
    approval=row.events.get(action="published")
    roles=set(privacy_sources.SOURCES[control])
    if control=="C02": roles={"act_scope","act_storage","gaid_reference","gaid_issue","retention_context",requirement_key}
    return {role:{**source,"publication_id":str(row.pk),"publication_sha256":row.sha256,
                  "publication_reviewed_by":approval.actor_id,"publication_reviewed_at":approval.created_at.isoformat()}
            for role,source in row.payload["passages"].items() if role in roles}


@account_api("GET")
def candidates(request):
    editor(request)
    return dict(reference=privacy_sources.REFERENCE,controls=privacy_sources.SOURCES,
        control_profiles={"C12":{"basis":"supporting_ndpa_recovery","cbn_route":"pending_licence_and_legal_review"},
            "C27":{"basis":"voluntary_publisher_context","licensed_clause_mapping":False,"professional_attestation":False},
            **{control:{"basis":BOUNDARIES[control],"requirements":keys,"legal_review":"pending"} for control,keys in CATALOGUE_REQUIREMENTS.items()}},
        missing_passage_ids=sorted({pid for sources in privacy_sources.SOURCES.values() for pid in sources.values()
                                   if not models.Passage.objects.filter(pk=pid).exists()}),
        note="Research candidates only. Verify the operative edition, full provisions, date basis and current directions before independent publication.")


@account_api("GET","POST")
def collection(request):
    verified(request.user)
    if request.method=="GET":
        rows=models.LibraryPublication.objects.order_by("-created_at")
        from .delegation import current
        if current() or not can_edit(request.user):
            rows=rows.filter(events__action="published")
        return [serialise(r) for r in rows[:100]]
    editor(request,"add_librarypublication")
    body=document(request)
    if set(body)!={"controls","effective_from","effective_until","date_basis","reason","source_passage_ids"}:
        raise Invalid("Send controls, effective_from, effective_until, date_basis, reason and source_passage_ids")
    controls=body["controls"]
    if not isinstance(controls,list) or not controls or any(c not in privacy_sources.SOURCES for c in controls if isinstance(c,str)) or any(not isinstance(c,str) for c in controls) or len(set(controls))!=len(controls):
        raise Invalid("Choose a unique nonempty list of supported publication controls")
    start=iso_day(body["effective_from"])
    end=iso_day(body["effective_until"]) if body["effective_until"] else None
    if (controls!=["C27"] and start<"2025-09-19") or end and end<start:
        raise Invalid("This publication profile supports periods from 19 September 2025; review historical/transitional source mappings separately. This is not a universal legal commencement date.")
    expected=privacy_sources.required(controls)
    if body["source_passage_ids"]!=expected:
        raise Invalid("Confirm the complete candidate source-role mapping and requirement context")
    snapshots={}
    for role,pid in expected.items():
        passage=models.Passage.objects.select_related("edition").filter(pk=pid).first()
        if not passage or len(''.join(c for c in passage.text if c.isalpha()))<30 or passage.quality!="extracted" or passage.edition.quality=="unverified":
            raise Invalid("Review an indexed native-text source; missing or unreviewed OCR text cannot be published")
        if service.digest(bytes(passage.edition.original))!=passage.edition_id:
            raise service.Conflict("Archived edition hash does not match its bytes")
        retrievals=list(models.Retrieval.objects.filter(hash=passage.edition_id,issue__isnull=True).order_by("url","date").values("url","date","filename","resolved"))
        if not retrievals: raise Invalid("Source provenance requires a retrieval date and URL")
        for retrieval in retrievals:
            if not retrieval["url"].startswith("https://") or not retrieval["date"]:
                raise Invalid("Source retrievals need an HTTPS source URL and retrieval date")
            iso_day(retrieval["date"][:10])
        snapshots[role]=dict(id=pid,locator=passage.locator,page=passage.page,text=passage.text,
            edition_sha256=passage.edition_id,source=passage.edition.ids,source_title=passage.edition.title,
            transcription_status=passage.quality,retrievals=retrievals)
    payload=dict(controls=sorted(controls),effective_from=start,effective_until=end,reference=privacy_sources.REFERENCE,
        date_basis=string(body["date_basis"],"date basis",4000),passages=snapshots,legal_review="pending")
    if "C02" in controls:
        payload["requirement_contracts"]={
            "processing_records":"Selected processing-register completeness and population evidence; supporting accountability method, not a claim that section 24 prescribes this exact register format.",
            "retention_schedule":"Reviewed customer retention policy, trigger, duration and basis; no universal duration or legal necessity inferred.",
            "retention_disposal":"Selected due-cohort/copy handling: corroborated disposal or reviewed preservation; preservation is not deletion.",
        }
    if "C03" in controls:
        payload.setdefault("requirement_contracts",{}).update({
            "dpia_screening":"Human-reviewed likely-high-risk screening for scoped controller processing; no automatic technology trigger or processor exemption.",
            "dpia_assessment":"Dated pre-processing DPIA content evidence under section 28(4), with full Schedule 4 context; not a legal adequacy certification.",
            "dpia_risk":"Human-reviewed risks, implementation evidence and residual decisions; continuing high risk requires escalation and prior consultation, never automatic launch clearance.",
        })
    if "C04" in controls:
        payload.setdefault("requirement_contracts",{}).update({
            "processor_contract":"Executed scoped written agreement and human-reviewed section 29/GAID Article 34 terms. Design evidence only; no automatic legal sufficiency or operating assurance.",
            "processor_review":"Explicit supplier/subprocessor population, dated performed reviews, check evidence and verified issue follow-up. Separate from contract design; no universal cadence, registration duty or CBN applicability inferred.",
        })
    if "C11" in controls:
        payload.setdefault("requirement_contracts",{}).update({
            "privacy_readiness":"Approved cited response-plan design and human-reviewed notification route rules; no exercise or actual notification inferred.",
            "privacy_exercise":"Performed tabletop/simulation, explicit population, trigger/deadline checks and verified follow-up; not a real incident notification.",
            "privacy_notification":"Actual breach records and separately reviewed route triggers, awareness, deadlines, delivery/content and phased follow-up; no auto-filing or inferred immediate-hour allowance.",
        })
    from .security_rules import REQUIREMENTS
    for control in ("C10","C26"):
        if control in controls:
            payload.setdefault("requirement_contracts",{}).update({key:
                "Supporting NDPA section 39 security evidence method; separate design/operation or risk/response decision. No universal measure, security standard, licence applicability or legal certification inferred."
                for key in REQUIREMENTS[control]})
    from .continuity_rules import REQUIREMENTS as CONTINUITY_REQUIREMENTS
    for control in ("C12","C27"):
        if control in controls:
            payload.setdefault("requirement_contracts",{}).update({key:
                "Customer-reviewed continuity evidence: separate design, performed recovery, backup usability and assurance scope/period. Supporting NDPA method or expressly voluntary/contractual baseline; no statutory objective, ISO certification or SOC attestation inferred."
                for key in CONTINUITY_REQUIREMENTS[control]})
    if "C27" in controls:
        payload["reference"]=("" if controls==["C27"] else privacy_sources.REFERENCE+"; ")+"continuity-evidence/1: voluntary publisher context only"
        payload["baseline_notice"]="ISO/AICPA publisher catalogue/landing pages are context only, not full licensed clauses. No standard certification or professional attestation is performed."
    selected=set(controls)&set(CATALOGUE_REQUIREMENTS)
    if selected:
        payload['reference']='catalogue-evidence/1; reviewed archived source roles; legal applicability pending'+('; '+payload['reference'] if selected!=set(controls) else '')
        payload['source_boundaries']={control:BOUNDARIES[control] for control in sorted(selected)}
        payload.setdefault('requirement_contracts',{}).update({key:BOUNDARIES[control] for control in selected for key in CATALOGUE_REQUIREMENTS[control]})
    row=models.LibraryPublication.objects.create(payload=payload,sha256=service.digest(service.canonical(payload).encode()),created_by=request.user)
    models.LibraryPublicationEvent.objects.create(publication=row,action="created",actor=request.user,reason=string(body["reason"],"reason",4000))
    return serialise(row,True)


@account_api("GET")
def detail(request,pid):
    verified(request.user)
    row=lookup(pid)
    from .delegation import current
    if status(row) in ("draft","returned") and (current() or not can_edit(request.user)):
        raise service.Missing("Publication unavailable")
    return serialise(row,True)


@account_api("POST")
def decide(request,pid,action):
    editor(request,"change_librarypublication")
    row=lookup(pid)
    intact(row)
    body=document(request)
    fields={"sha256","reason"}|({"acknowledge_source_review"} if action=="published" else set())
    if set(body)!=fields or body.get("sha256")!=row.sha256:
        raise service.Conflict("Review the exact publication sha256 and supply a reason")
    if action=="published" and body["acknowledge_source_review"] is not True:
        raise Invalid("Explicitly acknowledge review of the source text, completeness, provenance and date basis")
    if action in ("published","returned"):
        if status(row)!="draft": raise service.Conflict("Only an undecided draft can be reviewed")
        if row.created_by_id==request.user.pk: raise PermissionError("A different library editor must review this publication")
        # Revalidate provenance and indexed transcriptions immediately before approval.
        for s in row.payload["passages"].values():
            p=models.Passage.objects.select_related("edition").filter(pk=s["id"]).first()
            if not p or p.text!=s["text"] or p.quality!="extracted" or service.digest(bytes(p.edition.original))!=s["edition_sha256"]:
                raise service.Conflict("Source changed after drafting")
    elif action=="withdrawn":
        if status(row)!="published": raise service.Conflict("Only a published source package can be withdrawn")
    else: raise Invalid("Unknown publication decision")
    models.LibraryPublicationEvent.objects.create(publication=row,action=action,actor=request.user,reason=string(body["reason"],"review reason",4000))
    return serialise(row,True)
