"""Searchable metadata over existing immutable evidence, including historical versions."""
from django.db.models import Q, F, Exists, OuterRef
from . import models as m, service, delegation, shared_evidence
from .operational_records import pagination, member
from .evidence import Invalid, string, iso_day
from .views import api, document
from .planning import freeze


@api('GET')
def collection(request):
    # Metadata access follows existing evidence roles; delegated callers remain denied by guard.
    limit,offset=pagination(request,{'q','category','tag','period_start','period_end','entity','application','control_id','current','audit_cycle_id','audit_year'})
    qs=m.Evidence.objects.select_related('case','blob','catalogue_entry').filter(case__workspace=request.principal['workspace']).defer('original')
    from .audit_cycles import filter_ids
    cycle_ids = filter_ids(request, 'evidence')
    if cycle_ids is not None:
        qs = qs.filter(pk__in=cycle_ids)
    q=request.GET.get('q')
    if q:
        q=string(q,'query',200)
        qs=qs.filter(Q(filename__icontains=q)|Q(catalogue_entry__label__icontains=q)|Q(case__entity__icontains=q))
    for param,field in (('category','catalogue_entry__category'),('entity','case__entity'),('application','case__application'),('control_id','case__control')):
        if param in request.GET: qs=qs.filter(**{field:string(request.GET[param],param,300)})
    # Inclusive overlap with a requested historical review period. Unclassified files use assessment scope.
    if 'period_start' in request.GET:
        start=iso_day(request.GET['period_start'])
        qs=qs.filter(Q(catalogue_entry__period_end__gte=start)|Q(catalogue_entry__isnull=True,case__end__gte=start))
    if 'period_end' in request.GET:
        end=iso_day(request.GET['period_end'])
        if 'period_start' in request.GET and start>end: raise Invalid('Invalid search period')
        qs=qs.filter(Q(catalogue_entry__period_start__lte=end)|Q(catalogue_entry__isnull=True,case__start__lte=end))
    newer=m.Evidence.objects.filter(case_id=OuterRef('case_id'),filename=OuterRef('filename'),seq__gt=OuterRef('seq'))
    qs=qs.annotate(is_latest=~Exists(newer))
    if 'current' in request.GET:
        if request.GET['current'] not in ('true','false'): raise Invalid('current must be true or false')
        qs=qs.filter(is_latest=request.GET['current']=='true')
    # Tags are a bounded list; JSON containment is unsupported on SQLite.
    if 'tag' in request.GET:
        tag=string(request.GET['tag'],'tag',60)
        qs=qs.filter(pk__in=[r.evidence_id for r in m.EvidenceCatalogueEntry.objects.filter(evidence__case__workspace=request.principal['workspace']).iterator() if tag in r.tags])
    rows=[]
    for v in qs.order_by('-created','pk')[offset:offset+limit]:
        meta=getattr(v,'catalogue_entry',None)
        available=v.status in service.PROCESSED and bool(v.blob_id) and v.blob.state in ('available','clean') and not v.purged_at
        rows.append(dict(evidence_id=v.pk,assessment_id=v.case_id,filename=v.filename,version=v.seq,sha256=v.digest,created=v.created,
            entity=v.case.entity,application=v.case.application,control_id=v.case.control,current=v.is_latest,status=v.status,
            category=meta.category if meta else None,label=meta.label if meta else v.filename,tags=meta.tags if meta else [],
            period_start=meta.period_start if meta else v.case.start,period_end=meta.period_end if meta else v.case.end,
            classification_revision=meta.revision if meta else 0,download_url=f'/v1/assessments/{v.case_id}/evidence/{v.pk}/original' if available else None))
    m.AccessEvent.objects.create(workspace=request.principal['workspace'],actor=request.principal['actor'],resource='evidence-catalogue',operation='searched')
    return dict(count=qs.count(),limit=limit,offset=offset,evidence=rows,period_semantics='inclusive overlap; assessment period used when unclassified')


@api('POST')
def classify(request,eid):
    member(request,write=True)
    v=m.Evidence.objects.filter(pk=eid,case__workspace=request.principal['workspace']).first()
    if not v: raise service.Missing('Evidence unavailable')
    body=document(request)
    if set(body)!={'base_revision','category','label','period_start','period_end','tags'}: raise Invalid('Send base_revision, category, label, period_start, period_end and tags')
    start,end=iso_day(body['period_start']),iso_day(body['period_end'])
    if start>end: raise Invalid('Invalid evidence period')
    tags=body['tags']
    if not isinstance(tags,list) or len(tags)>20: raise Invalid('Supply up to 20 tags')
    tags=[string(t,'tag',60) for t in tags]
    if len(set(tags))!=len(tags): raise Invalid('Duplicate tags')
    row=m.EvidenceCatalogueEntry.objects.filter(evidence=v).first()
    revision=row.revision if row else 0
    if type(body['base_revision']) is not int or body['base_revision']!=revision: raise service.Conflict('Classification revision changed')
    values=dict(category=string(body['category'],'category',80),label=string(body['label'],'label',200),period_start=start,period_end=end,tags=tags,updated_by=request.user)
    if row:
        if m.EvidenceCatalogueEntry.objects.filter(pk=row.pk,revision=revision).update(**values,revision=F('revision')+1)!=1: raise service.Conflict('Classification changed')
    else: row=m.EvidenceCatalogueEntry.objects.create(evidence=v,**values)
    m.EvidenceCatalogueRevision.objects.create(entry=row,revision=revision+1,payload=freeze({k:v for k,v in values.items() if k!='updated_by'}),actor=request.user)
    # Full prior metadata is retained in an immutable event; the uploaded filename/bytes never change.
    m.AccessEvent.objects.create(workspace=request.principal['workspace'],actor=request.principal['actor'],resource='evidence-classification/'+eid,operation='revision:'+str(revision+1))
    return dict(evidence_id=eid,revision=revision+1,filename_unchanged=True)
