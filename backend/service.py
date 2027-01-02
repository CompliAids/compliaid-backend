"""Tenant-scoped evidence versions, confirmed facts and append-only assessments."""
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES as CATALOGUE_BOUNDARIES
import hashlib
import json
import sqlite3
from pathlib import Path
from uuid import uuid4
from . import library, rules, proposals, control_registry as registry
from .evidence import Invalid, ExtractionUnavailable, LIMIT, extract, iso_day, string
from . import models, private_storage

PROCESSED = {"ready_for_review", "needs_page_review"}

def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",",":"))


class Missing(LookupError):
    pass


class Gone(LookupError):
    pass


class Conflict(Exception):
    pass


def require_reviewer(user):
    if user["role"] != "reviewer":
        raise PermissionError("Reviewer permission required")


def case_values(db, user, body):
    start, end = iso_day(body.get("start")), iso_day(body.get("end"))
    control = body.get("control", "C08")
    if start > end or not isinstance(control, str) or control not in registry.SUPPORTED:
        raise Invalid("Choose an ordered date range and a supported control: "+", ".join(sorted(registry.SUPPORTED)))
    if not db.execute("SELECT 1 FROM control WHERE id=?", (control,)).fetchone():
        raise Conflict("Import the regulatory library first")
    publication_id=None
    if control in ("C02","C03","C04","C06","C07","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
        from .publications import eligible
        publication_id=eligible(body.get("publication_id"),control,start,end).pk.hex
    elif body.get("publication_id") is not None:
        raise Invalid("Select a control that supports reviewed source publications")
    if control!="C11" and any(body.get(k) is not None for k in ("response_input_id","response_observed_at")):
        raise Invalid("Response-plan binding fields are only for C11")
    requirement_key=processing_input_id=register_observed_at=None
    if control in ("C02","C03","C04"):
        from .processing_register import eligible
        candidate=dict(control=control,workspace=user["workspace"],entity=body.get("entity"),application=body.get("application"),environment=body.get("environment"),start=start,end=end,
            requirement_key=body.get("requirement_key"),processing_input_id=body.get("processing_input_id"),register_observed_at=body.get("register_observed_at"))
        for key in ("entity","application","environment"): candidate[key]=string(candidate[key],key)
        binding=eligible(candidate)
        requirement_key=candidate["requirement_key"]; processing_input_id=binding["input"].pk.hex; register_observed_at=candidate["register_observed_at"]
    elif control=="C11":
        from .response_inputs import eligible
        if any(body.get(k) is not None for k in ("processing_input_id","register_observed_at")): raise Invalid("Use C11 response_input_id and response_observed_at")
        candidate=dict(control=control,workspace=user["workspace"],publication_id=publication_id,entity=body.get("entity"),application=body.get("application"),environment=body.get("environment"),start=start,end=end,
            requirement_key=body.get("requirement_key"),response_input_id=body.get("response_input_id"),response_observed_at=body.get("response_observed_at"))
        for key in ("entity","application","environment"): candidate[key]=string(candidate[key],key)
        binding=eligible(candidate)
        requirement_key=candidate["requirement_key"]; processing_input_id=binding["input"].pk.hex; register_observed_at=candidate["response_observed_at"]
    elif control in ("C10","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
        REQUIREMENTS=registry.MODULES[control].REQUIREMENTS
        if body.get("requirement_key") not in REQUIREMENTS[control]: raise Invalid("Select a separate supported security requirement_key")
        if any(body.get(k) is not None for k in ("processing_input_id","register_observed_at")): raise Invalid("This control uses confirmed evidence directly, without a processing-register binding")
        requirement_key=body["requirement_key"]
    elif any(body.get(k) is not None for k in ("requirement_key","processing_input_id","register_observed_at")):
        raise Invalid("Processing-register binding fields are only for C02/C03/C04")
    return dict(entity=string(body.get("entity"),"entity"),application=string(body.get("application"),"application"),
        environment=string(body.get("environment"),"environment"),start=start,end=end,control=control,
        publication_id=publication_id,requirement_key=requirement_key,processing_input_id=processing_input_id,register_observed_at=register_observed_at)


def create_case(db,user,body):
    values=case_values(db,user,body)
    cid=uuid4().hex
    fields=('entity','application','environment','start','end','control','publication_id','requirement_key','processing_input_id','register_observed_at')
    db.execute("INSERT INTO assessment(id,workspace,entity,application,environment,start,end,control,publication_id,requirement_key,processing_input_id,register_observed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (cid,user['workspace'],*(values[k] for k in fields)))
    return {'id':cid}


def get_case(db, user, cid):
    row = db.execute("SELECT * FROM assessment WHERE id=? AND workspace=?", (cid,user["workspace"])).fetchone()
    if not row:
        raise Missing("Assessment unavailable")
    result={**dict(row),"assessment_period":row["start"]+" to "+row["end"]}
    for key in ("requirement_key","processing_input_id","register_observed_at"):
        if result.get(key) is None: result.pop(key,None)
    if result.get("publication_id") is None:
        # Preserve the pre-publication snapshot shape and run idempotency for existing controls.
        result.pop("publication_id",None)
    if result["control"]=="C11":
        result["response_input_id"]=result.pop("processing_input_id",None)
        result["response_observed_at"]=result.pop("register_observed_at",None)
    return result


def versions(db, cid):
    from . import shared_evidence
    shared_evidence.require_access(cid)
    result = [dict(r) for r in db.execute("""SELECT e.id,e.filename,e.seq,e.digest,e.status,e.issue,e.actor,e.created
        FROM evidence e WHERE case_id=? AND seq=(SELECT max(seq) FROM evidence
        WHERE case_id=e.case_id AND filename=e.filename) ORDER BY filename""", (cid,))]
    native={r["id"] for r in result}
    case_workspace=models.Assessment.objects.get(pk=cid).workspace
    for link in models.RequirementEvidenceLink.objects.select_related("evidence__case").filter(requirement__case_id=cid,revoked_at__isnull=True):
        v=link.evidence
        if v.case_id==cid or v.pk in native: continue
        if v.case.workspace!=case_workspace: raise Conflict("Cross-workspace evidence link")
        result.append(dict(id=v.pk,filename=v.filename,seq=v.seq,digest=v.digest,status=v.status,issue=v.issue,actor=v.actor,created=v.created,
            source_assessment_id=v.case_id,evidence_link_id=str(link.pk),source_superseded=shared_evidence.superseded(v)))
    result.sort(key=lambda v:(v["filename"],v["id"]))
    stored = {v.pk:v for v in models.Evidence.objects.select_related("blob", "case").filter(pk__in=[r["id"] for r in result])}
    for row in result:
        row["storage_state"] = private_storage.metadata(stored[row["id"]].blob)["state"]
        if row["status"] in ("purging", "purged"):
            row["storage_state"] = row["status"]
        if row["storage_state"] in ("available","clean") and not private_storage.released(stored[row["id"]]):
            row["storage_state"] = "integrity_error"
    return result


def upload(db, user, case, name, data):
    name = string(name, "filename",200)
    if any(c in name for c in '/\\:\r\n') or not 0 < len(data) <= LIMIT:
        raise Invalid("Supply a plain filename and a file of 1 byte to 5 MiB")
    sha = digest(data)
    prev = db.execute("SELECT id,seq,digest,status,issue FROM evidence WHERE case_id=? AND filename=? ORDER BY seq DESC LIMIT 1",
                      (case["id"],name)).fetchone()
    if prev and prev["digest"] == sha and prev["status"] not in ("purging", "purged"):
        version = models.Evidence.objects.select_related("blob", "case").get(pk=prev["id"])
        return {**dict(prev), "storage":private_storage.metadata(version.blob)}
    blob = private_storage.store(user["workspace"], data, user["actor"])
    eid, seq = uuid4().hex, prev["seq"]+1 if prev else 1
    version = models.Evidence.objects.create(id=eid, case_id=case["id"], filename=name, seq=seq, digest=sha,
        original=b"", blob=blob, status="queued", actor=user["actor"])
    issue_text = None
    try:
        private_storage.ensure_available(version, user["actor"])
        status, rows = extract(name,data,case)
    except Conflict as exc:
        status, rows, issue_text = "held", [], str(exc)
    except Invalid as exc:
        status, rows, issue_text = "rejected", [], str(exc)
    except ExtractionUnavailable as exc:
        version.refresh_from_db()
        status, rows, issue_text = ("held" if version.blob.state not in ("available","clean") else "processing_failed"), [], str(exc)
    version.status, version.issue = status, issue_text
    version.save(update_fields=["status", "issue"])
    db.executemany("INSERT INTO exhibit(version,locator,body) VALUES(?,?,?)", [(eid,loc,body) for loc,body in rows])
    from .evidence import store_extraction
    store_extraction(version, rows)
    version.refresh_from_db()
    return dict(id=eid,seq=seq,digest=sha,status=status,issue=issue_text,storage=private_storage.metadata(version.blob))


def get_version(db, case, eid, raw=False):
    from . import shared_evidence
    version=shared_evidence.version(case["id"],eid,historical=True)
    row={k:getattr(version,k) for k in ("id","seq","digest","filename","status","issue")}
    if version.case_id!=case["id"]: row["source_assessment_id"]=version.case_id
    if raw:
        return private_storage.evidence_bytes(version, case["workspace"])
    if version.status in ("purging", "purged"):
        return {**dict(row), "rows":[], "content_available":False, "purged_at":version.purged_at}
    private_storage.require_versions(case["id"], [eid])
    extraction=models.EvidenceExtraction.objects.filter(evidence_id=eid,sha256=version.digest).first()
    return {**dict(row),"extraction":extraction.metadata if extraction else None,"rows":[dict(r) for r in db.execute(
        "SELECT locator,body FROM exhibit WHERE version=? ORDER BY rowid",(eid,))]}


def latest_confirmation(db, cid):
    return db.execute("SELECT * FROM confirmation WHERE case_id=? ORDER BY rev DESC LIMIT 1",(cid,)).fetchone()


def candidates(db, case):
    if case["control"]=="C11":
        from .response_inputs import bound
        with bound(case): return _candidates(db,case)
    if case["control"] in ("C02","C03","C04"):
        from .processing_register import bound
        with bound(case): return _candidates(db,case)
    return _candidates(db,case)


def _candidates(db, case):
    """Offer typed imports only when entity, application and environment match the assessment."""
    proposed, issues, details = [], [], []
    for item in versions(db,case["id"]):
        if item["status"] == "rejected":
            continue
        if item["status"] not in PROCESSED or item["storage_state"] not in ("available","clean"):
            issues.append({"version":item["id"], "issue":"Document processing is incomplete; inspect its processing job."})
            continue
        for loc,body in db.execute("SELECT locator,body FROM exhibit WHERE version=?",(item["id"],)):
            if not body.strip():
                issues.append({"version": item["id"], "locator": loc,
                               "issue": "No extracted text. Visually review the original page."})
                continue
            raw = None
            if loc.startswith("record:"):
                raw = json.loads(body)
            if not isinstance(raw,dict) or "kind" not in raw:
                for proposal in proposals.prose(body, case, item["id"], loc):
                    try:
                        fact = rules.validate_fact(proposal["fact"],case,{(item["id"],loc)})
                        proposed.append(fact)
                        details.append(proposal)
                    except ValueError as exc:
                        issues.append({"version":item["id"],"locator":loc,"issue":str(exc)})
                continue
            ref = {"version":item["id"],"locator":loc}
            try:
                for field in ("entity", "application", "environment"):
                    actual = raw.get(field)
                    if (not isinstance(actual, str)
                            or " ".join(actual.split()).casefold() != " ".join(case[field].split()).casefold()):
                        raise Invalid(f"{field}: document has {actual!r}; assessment expects {case[field]!r}")
                if isinstance(raw.get("pair_count"),str) and raw["pair_count"].isascii() and raw["pair_count"].isdigit():
                    raw["pair_count"] = int(raw["pair_count"])
                fact = rules.validate_fact({**raw,**ref},case,{(item["id"],loc)})
                proposed.append(fact)
                details.append({"fact": fact, "status": "needs_review", "method": "typed_record",
                                "extractor_version": proposals.VERSION, "citation": {**ref, "excerpt": body},
                                "uncertainty": ["Verify the imported values against this source record."]})
            except ValueError as exc:
                issues.append({**ref,"issue":str(exc)})
    if case["control"] in ("C02","C03","C04"):
        from .processing_register import proposals as register_proposals
        extra,extra_details,extra_issues=register_proposals(db,case,versions(db,case["id"]))
        for fact,detail in zip(extra,extra_details):
            if fact not in proposed: proposed.append(fact); details.append(detail)
        issues.extend(extra_issues)
    if case["control"]=="C11":
        from .response_inputs import proposals as response_proposals
        extra,extra_details,extra_issues=response_proposals(db,case,versions(db,case["id"]))
        for fact,detail in zip(extra,extra_details):
            if fact not in proposed: proposed.append(fact); details.append(detail)
        issues.extend(extra_issues)
    schedules = {f["cadence"] for f in proposed if f["kind"] == "schedule"}
    if len(schedules) > 1:
        issues.append({"issue": "Conflicting review schedules. Resolve which schedule applied before confirming."})
        for detail in details:
            if detail["fact"]["kind"] == "schedule":
                detail["uncertainty"].append("Other passages propose a different review schedule.")
    extraction_metadata={e.evidence_id:e.metadata for e in models.EvidenceExtraction.objects.filter(
        evidence_id__in={d.get("citation",{}).get("version") for d in details})}
    for detail in details:
        ref=detail.get("citation",{})
        metadata=extraction_metadata.get(ref.get("version"),{})
        if metadata.get("locators",{}).get(ref.get("locator"),{}).get("method")=="tesseract_ocr":
            detail.setdefault("uncertainty",[]).append("OCR text may misread names, numbers and layout. Verify against the original image/page before confirming.")
    return {"facts":proposed,"issues":issues,"proposals":details,
            "status": "awaiting_fact_confirmation"}


def confirm(db, user, case, body):
    if case["control"]=="C11":
        from .response_inputs import bound
        with bound(case): return _confirm(db,user,case,body)
    if case["control"] in ("C02","C03","C04"):
        from .processing_register import bound
        with bound(case): return _confirm(db,user,case,body)
    return _confirm(db,user,case,body)


def _confirm(db, user, case, body):
    require_reviewer(user)
    current = versions(db,case["id"])
    current_ids = [v["id"] for v in current]
    if body.get("versions") != current_ids:
        raise Conflict("Refresh evidence versions before confirming")
    if not current or any(v["status"] not in PROCESSED or v["storage_state"] not in ("available","clean") for v in current):
        raise Conflict("Resolve incomplete, rejected or missing evidence before confirming")
    previous = latest_confirmation(db,case["id"])
    if body.get("base_revision") != (previous["rev"] if previous else 0):
        raise Conflict("Fact revision changed")
    raw = body.get("facts")
    if not isinstance(raw,list) or len(raw)>5000:
        raise Invalid("Supply up to 5000 confirmed facts")
    available = {(v["id"],r[0]) for v in current for r in db.execute("SELECT locator FROM exhibit WHERE version=?",(v["id"],))}
    facts = [rules.validate_fact(f,case,available) for f in raw]
    from . import shared_evidence
    shared_evidence.fresh(case["id"],current_ids)
    link_state=canonical(shared_evidence.link_snapshot(case["id"]))
    rev = body["base_revision"]+1
    db.execute("INSERT INTO confirmation(case_id,rev,facts,versions,actor,link_state) VALUES(?,?,?,?,?,?)",
               (case["id"],rev,canonical(facts),canonical(current_ids),user["actor"],link_state))
    return {"revision":rev}


def regulatory_basis(db, case, facts):
    if case["control"] in ("C02","C03","C04","C06","C07","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
        from .publications import basis
        if case["control"] in ("C02","C03","C04"):
            from .processing_register import current
            current(case)
        if case["control"]=="C11":
            from .response_inputs import current
            current(case)
        return basis(case["publication_id"],case["control"],case["start"],case["end"],case.get("requirement_key"))
    if case["control"] != "C08":
        basis = {loc: library.citation(db, loc) for loc in registry.PROVISIONS[case["control"]]}
        basis["scope"] = library.citation(db,"page:5")
        for key, citation in basis.items():
            if key == "scope":
                continue
            start, end = (library.as_of(db,"B02."+key,case[day]) for day in ("start","end"))
            if not start or start != end or start["passage_id"] != citation["id"]:
                raise Conflict("This period needs a different or split rule release. Refer the regulatory mapping for review.")
            citation["dated_revision"] = start
        return basis
    basis = {"periodic_review":library.citation(db,"III.1.1.b"),"scope":library.citation(db,"page:5")}
    if any(f["kind"]=="role_ended" for f in facts):
        basis["role_change"] = library.citation(db,"III.1.1.c")
    for key in ("periodic_review","role_change"):
        if key in basis:
            series = "B02."+basis[key]["locator"]
            start = library.as_of(db,series,case["start"])
            end = library.as_of(db,series,case["end"])
            if not start or start != end or start["passage_id"] != basis[key]["id"]:
                raise Conflict("This period needs a different or split rule release. Refer the regulatory mapping for review.")
            basis[key]["dated_revision"] = start
    return basis


def assess(db,user,case):
    from . import shared_evidence
    conf = latest_confirmation(db,case["id"])
    evidence = versions(db,case["id"])
    if not conf or any(v["status"] not in PROCESSED or v["storage_state"] not in ("available","clean") for v in evidence) or json.loads(conf["versions"]) != [v["id"] for v in evidence]:
        raise Conflict("Confirm facts against the current evidence before running")
    if not shared_evidence.confirmation_current(conf,case["id"]): raise Conflict("Evidence links changed; confirm facts again")
    shared_evidence.fresh(case["id"],[v["id"] for v in evidence])
    facts = json.loads(conf["facts"])
    result = dict(case=case,rule_version=rules.version(case["control"]),regulatory_basis=regulatory_basis(db,case,facts),applicability=registry.applicability(case["control"]),
                  legal_review="pending", review_status="awaiting_review", facts=facts, fact_revision=conf["rev"],
                  facts_confirmed_by=conf["actor"],evidence=evidence,findings=rules.evaluate(facts,case["control"],case))
    links=shared_evidence.link_snapshot(case["id"])
    if case["control"] in ("C02","C03","C04"):
        from .processing_register import snapshot
        result["processing_register"]=snapshot(case)
    if case["control"]=="C11":
        from .response_inputs import snapshot
        result["response_plan"]=snapshot(case)
    if links: result["evidence_links"]=links
    saved = canonical(result)
    fingerprint = digest(saved.encode())
    existing = db.execute("SELECT id FROM run WHERE case_id=? AND fingerprint=?", (case["id"],fingerprint)).fetchone()
    if existing:
        return {"id":existing["id"]}
    rid = uuid4().hex
    db.execute("INSERT INTO run(id,case_id,fingerprint,snapshot,actor) VALUES(?,?,?,?,?)",
               (rid,case["id"],fingerprint,saved,user["actor"]))
    return {"id":rid}


def read_run(db,case,rid):
    row = db.execute("SELECT snapshot FROM run WHERE case_id=? AND id=?",(case["id"],rid)).fetchone()
    if not row:
        raise Missing("Run unavailable")
    result = json.loads(row["snapshot"])
    signoff = db.execute("SELECT outcome,reason,actor,created FROM decision WHERE run_id=?",(rid,)).fetchone()
    if signoff:
        result.update(review_status=signoff["outcome"],review_decision=dict(signoff))
    return result


def review(db,user,case,rid,body):
    require_reviewer(user)
    result = read_run(db,case,rid)
    if user["actor"] == result["facts_confirmed_by"]:
        raise PermissionError("An independent reviewer must sign off")
    if body.get("outcome") not in ("accepted","returned"):
        raise Invalid("Choose accepted or returned")
    if result["review_status"] != "awaiting_review":
        raise Conflict("Run was already reviewed")
    reason=string(body.get("reason"),"review reason",2000)
    if case["control"] in ("C03","C04","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
        if case["control"] in CATALOGUE_REQUIREMENTS and body.get("acknowledge_catalogue_review") is not True:
            raise Invalid("Explicit named human catalogue scope, authority and evidence review is required")
        if case["control"] in ("C12","C27") and body.get("acknowledge_continuity_review") is not True:
            raise Invalid("Explicit human continuity scope/objective/assurance review acknowledgement is required")
        if case["control"] in ("C10","C26") and body.get("acknowledge_security_review") is not True:
            raise Invalid("Explicit human security-measure/risk-decision review acknowledgement is required")
        if case["control"]=="C11" and (body.get("acknowledge_notification_triggers") is not True or body.get("acknowledge_notification_deadlines") is not True):
            raise Invalid("Explicit human notification trigger and deadline review acknowledgements are required")
        if case["control"]=="C04" and body.get("acknowledge_processor_review") is not True:
            raise Invalid("Explicit human processor scope and selected contract/review evidence acknowledgement is required")
        if case["control"]=="C03" and (body.get("acknowledge_trigger_review") is not True or (case["requirement_key"]=="dpia_risk" and body.get("acknowledge_risk_review") is not True)):
            raise Invalid("Explicit human trigger review is required; risk requirements also require acknowledge_risk_review")
        if body["outcome"]=="accepted":
            regulatory_basis(db,case,result["facts"])
            conf=latest_confirmation(db,case["id"])
            from . import shared_evidence
            if not conf or conf["rev"]!=result["fact_revision"] or not shared_evidence.confirmation_current(conf,case["id"]):
                raise Conflict("Confirm and assess the current evidence before accepting the reviewed decisions")
            current=versions(db,case["id"])
            if json.loads(conf["versions"])!=[v["id"] for v in current] or any(v["status"] not in PROCESSED or v["storage_state"] not in ("available","clean") for v in current):
                raise Conflict("Evidence changed or is no longer available; reassess before accepting the reviewed decisions")
            shared_evidence.fresh(case["id"],[v["id"] for v in result["evidence"]])
        reason="[Human catalogue scope, authority and selected requirement reviewed] "+reason if case["control"] in CATALOGUE_REQUIREMENTS else "[Human continuity scope, objectives and assurance reviewed] "+reason if case["control"] in ("C12","C27") else "[Human security scope and measure/risk decisions reviewed] "+reason if case["control"] in ("C10","C26") else "[Human notification triggers and deadlines reviewed] "+reason if case["control"]=="C11" else "[Human processor scope and selected contract/review evidence acknowledged] "+reason if case["control"]=="C04" else "[Human trigger review acknowledged"+("; human risk review acknowledged" if case["requirement_key"]=="dpia_risk" else "")+"] "+reason
    db.execute("INSERT INTO decision(run_id,outcome,reason,actor) VALUES(?,?,?,?)",
               (rid,body["outcome"],reason,user["actor"]))
    return {"review_status":body["outcome"],"legal_review":"pending"}

