"""Version-pinned references to existing evidence. No bytes or excerpts are copied."""
from django.db.models import Q
from . import models, service, private_storage


def _direct_dependencies(case_id):
    # Include revoked history: old reports/reviews can still contain its citations.
    ids={case_id}|set(models.RequirementEvidenceLink.objects.filter(requirement__case_id=case_id).values_list("evidence__case_id",flat=True))
    for snap in models.RequirementLifecycleDecision.objects.filter(requirement__case_id=case_id).values_list("snapshot",flat=True):
        ids.update(snap.get("dependency_case_ids",[]))
    tasks=models.RemediationTask.objects.filter(Q(source_run__case_id=case_id)|Q(submissions__case_id=case_id)).distinct()
    ids.update(tasks.values_list("source_run__case_id",flat=True))
    ids.update(models.FixSubmission.objects.filter(task__in=tasks).values_list("case_id",flat=True))
    ids.update(models.RemediationRetest.objects.filter(submission__task__in=tasks).values_list("run__case_id",flat=True))
    ids.update(models.RequirementEvidenceLink.objects.filter(requirement__case_id__in=list(ids)).values_list("evidence__case_id",flat=True))
    return ids


def dependencies(case_id):
    # Register versions can cite earlier assessments. Traverse iteratively, including
    # input history, so later edits cannot leak an older source through a scoped grant.
    ids=_direct_dependencies(case_id); pending=list(ids); seen=set()
    while pending:
        cid=pending.pop()
        if cid in seen: continue
        seen.add(cid)
        record=models.Assessment.objects.filter(pk=cid,processing_input__isnull=False).values_list("processing_input__record_id",flat=True).first()
        if record is None: continue
        sources=set()
        for payload in models.DocumentInputVersion.objects.filter(record_id=record).values_list("payload",flat=True):
            for ref in payload.get("citations",[]): sources.update((ref["assessment_id"],ref["source_assessment_id"]))
        for source in sources:
            extra=_direct_dependencies(source)
            pending.extend(extra-seen); ids.update(extra)
    return ids


def require_access(case_id, ids=None):
    from .delegation import require_cases
    needed=dependencies(case_id)
    if ids is not None:
        needed.update(models.Evidence.objects.filter(pk__in=ids).values_list("case_id",flat=True))
    require_cases(needed)


def versions_for_case(case_id, ids=None, historical=False):
    case=models.Assessment.objects.filter(pk=case_id).first()
    if not case: raise service.Missing("Assessment unavailable")
    links=models.RequirementEvidenceLink.objects.filter(requirement__case_id=case_id,requirement__case__workspace=case.workspace)
    if not historical: links=links.filter(revoked_at__isnull=True)
    query=models.Evidence.objects.select_related("case","blob").filter(case__workspace=case.workspace).filter(
        Q(case_id=case_id)|Q(pk__in=links.values("evidence_id")))
    if ids is not None: query=query.filter(pk__in=ids)
    require_access(case_id,ids)
    return query


def version(case_id, eid, historical=False):
    row=versions_for_case(case_id,[eid],historical).first()
    if not row or row.blob_id and row.blob.workspace!=row.case.workspace:
        raise service.Missing("Evidence unavailable")
    return row


def superseded(row):
    return models.Evidence.objects.filter(case_id=row.case_id,filename=row.filename,seq__gt=row.seq).exists()


def fresh(case_id, ids):
    for row in versions_for_case(case_id,ids):
        if row.case_id!=case_id and superseded(row):
            raise service.Conflict("A linked source version was superseded; review and replace its link before assessment")


def link_snapshot(case_id):
    return [dict(id=str(l.pk),requirement_id=str(l.requirement_id),evidence_id=l.evidence_id,source_assessment_id=l.evidence.case_id)
        for l in models.RequirementEvidenceLink.objects.select_related("evidence").filter(
            requirement__case_id=case_id,revoked_at__isnull=True).exclude(evidence__case_id=case_id).order_by("pk")]


def confirmation_current(conf,case_id):
    import json
    return (json.loads(conf["link_state"]) if conf["link_state"] else [])==link_snapshot(case_id)
