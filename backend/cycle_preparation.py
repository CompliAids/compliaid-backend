"""Native guided setup, pinned carry-forward proposals and reviewed atomic assignments."""
from datetime import date,timedelta
from types import SimpleNamespace
from uuid import uuid4
from django.db import IntegrityError,transaction
from django.db.models import F
from django.utils import timezone
from . import models as m,audit_cycles as cycles,planning,organisations,service,compliance,publications,document_inputs,private_storage,shared_evidence
from .db import queries
from .views import api,document,control_catalogue
from .evidence import Invalid,string

LIMIT=50


def exact(body,keys):
    if not isinstance(body,dict) or set(body)!=set(keys): raise Invalid('Send exactly: '+', '.join(keys))


def sequence(value,label,maximum=LIMIT):
    if not isinstance(value,list) or not 1<=len(value)<=maximum: raise Invalid(f'{label} must contain 1..{maximum} records')
    return value


def fp(value): return service.digest(service.canonical(planning.freeze(value)).encode())


def member(request,manage=False): return cycles.member(request,manage)


def company(request,oid): return organisations.organisation(request.principal,planning.uid(oid))


def record(request,row,action,reason,data):
    m.CyclePreparationEvent.objects.create(preparation=row,revision=row.revision,action=action,actor=request.user,reason=reason,data=planning.freeze(data))
    m.AccessEvent.objects.create(workspace=str(row.workspace_id),actor=request.principal['actor'],resource='cycle-preparations/'+str(row.pk),operation=action)


@api('GET')
def discovery(request):
    person=member(request);cycle=cycles.cycle_for(request,planning.uid(request.GET['audit_cycle_id'])) if request.GET.get('audit_cycle_id') else None
    org=company(request,request.GET['organisation_id']) if request.GET.get('organisation_id') else None
    catalogue=control_catalogue()
    if request.GET.get('control_id'): catalogue=[c for c in catalogue if c['id']==request.GET['control_id']]
    sources=[]
    for pub in m.LibraryPublication.objects.filter(events__action='published').distinct().order_by('-created_at')[:100]:
        if publications.status(pub)!='published': continue
        publications.intact(pub)
        for control in pub.payload['controls']:
            if not any(c['id']==control for c in catalogue): continue
            errors=[]
            if cycle:
                try: publications.eligible(str(pub.pk),control,str(cycle.start),str(cycle.end))
                except (Invalid,service.Conflict,service.Missing) as exc: errors.append(str(exc))
            sources.append(dict(id=str(pub.pk),control_id=control,sha256=pub.sha256,effective_from=pub.payload['effective_from'],effective_until=pub.payload.get('effective_until'),
                period_eligible=not errors if cycle else None,issues=errors,passages=[dict(role=role,id=p['id'],title=m.Edition.objects.get(pk=p['edition_sha256']).title,
                    page=p.get('page'),locator=p.get('locator'),excerpt=p['text'][:600]) for role,p in pub.payload['passages'].items()]))
    for control in catalogue:
        indexed=[]
        for identity in planning.suggested_sources(control['id']):
            passage=m.Passage.objects.select_related('edition').filter(pk=identity).first()
            if passage: indexed.append(dict(id=identity,title=passage.edition.title,locator=passage.locator,page=passage.page,excerpt=passage.text[:600],quality=passage.quality,edition_sha256=passage.edition_id))
        control.update(indexed_source_choices=indexed,selection_is_not_applicability=True)
    bindings=[]
    inputs=m.DocumentInputVersion.objects.select_related('record').filter(record__workspace=person.workspace,revision=F('record__revision'))
    if org: inputs=inputs.filter(record__organisation=org)
    for version in inputs.order_by('-created_at')[:100]:
        if document_inputs.status(version)!='approved': continue
        bindings.append(dict(id=str(version.pk),title=version.record.title,revision=version.revision,sha256=version.sha256,kind=version.payload.get('kind'),scope=version.payload.get('scope'),
            profile_name=version.payload.get('profile',{}).get('legal_name'),fields=['processing_input_id','response_input_id'],note='Select the appropriate kind/scope; existing binding validators remain authoritative.'))
    companies=[]
    for organisation in m.Organisation.objects.filter(workspace=str(person.workspace_id)).order_by('pk')[:100]:
        profile=organisations.current(organisation)
        companies.append(dict(id=str(organisation.pk),profile=organisations.serialise(profile) if profile else None,
            licence_choices=[dict(id=v.pk,**planning.freeze(organisations.serialise(v))) for licence in organisation.licences.all() if (v:=organisations.current(licence))]))
    return dict(organisations=companies,controls=catalogue,published_source_choices=sources,approved_input_choices=bindings,
        owner_choices=list(m.Membership.objects.filter(workspace=person.workspace,active=True,user__is_active=True,role__in=('owner','admin','reviewer','contributor')).values('user_id','user__email','role')),
        cycle=cycles.data(cycle) if cycle else None,existing_apis=dict(organisations='/v1/organisations',plans='/v1/plans',assessments='/v1/assessments',requirements='/v1/compliance/requirements'),
        assessment_fields=dict(common=['entity','application','environment','start','end','control'],source_selection=['publication_id','requirement_key'],
            processing_register=['processing_input_id','register_observed_at'],breach_plan=['response_input_id','response_observed_at']),
        limitations=['Choices are not a legal applicability decision. No whole-workspace compliance percentage is inferred.','Discovery lists are bounded to 100 organisations, publications and input versions.'])


@api('GET')
def status(request,cid):
    cycle=cycles.cycle_for(request,cid);org=company(request,request.GET['organisation_id']) if request.GET.get('organisation_id') else None
    links=cycles.active_links(cycle);plans=m.CompliancePlan.objects.filter(pk__in=links.values('plan_id'))
    if org: plans=plans.filter(organisation=org)
    configurations=[planning.item_data(plan,item) for plan in plans for item in plan.items.select_related('control')]
    requirements=m.WorkspaceRequirement.objects.filter(workspace=cycle.workspace,case_id__in=links.values('assessment_id'))
    profile=organisations.current(org) if org else None;verification=organisations.decision(profile) if profile else None
    return dict(cycle=cycles.data(cycle),organisation_id=str(org.pk) if org else None,
        prerequisites=dict(company_profile=bool(profile),company_verified=bool(verification and verification.outcome=='verified'),
            plan_created=plans.exists(),planned_controls=len(configurations),pending_applicability=sum(c['applicability']=='unresolved' for c in configurations),
            ready_planned_controls=sum(c['ready_for_evidence'] for c in configurations),linked_assessments=links.filter(assessment__isnull=False).count(),
            registered_requirements=requirements.count(),requirements_without_owner=requirements.filter(owner__isnull=True).count()),
        next_actions=[dict(action='company_and_licence_details',endpoint='/v1/organisations'),dict(action='choose_scoped_sources_and_bindings',endpoint='/v1/workspace-setup/discovery?audit_cycle_id='+str(cycle.pk)),
            dict(action='human_applicability_review',endpoint='/v1/plans/{plan_id}/items/{item_id}/applicability'),dict(action='new_assessments_and_separate_requirements',endpoint='/v1/assessments')],
        note='Setup completeness, evidence support, human Met approval and legal applicability are separate. Requirement counts cover the selected cycle, not a verified organisation mapping. Missing prerequisites do not prevent saving a draft plan.')


def plan_command(request,cycle,body):
    exact(body,['organisation_id','name','activity','application','environment','licence_version_ids','controls'])
    org=company(request,body['organisation_id']);prototype=SimpleNamespace(organisation=org)
    command={k:body[k] for k in body if k!='controls'};command.update(start=str(cycle.start),end=str(cycle.end))
    values=planning.plan_values(request.principal,prototype,command);values.pop('created_by',None)
    controls=[];seen=set()
    for config in sequence(body['controls'],'controls',30):
        exact(config,['control_id','source_passage_ids','owner_user_id','cadence','cadence_basis','due_date','evidence_requests'])
        identity=string(config['control_id'],'control ID',20)
        if identity in seen: raise Invalid('Select each planned control once')
        control=m.Control.objects.filter(pk=identity).first()
        if not control: raise service.Missing('Indexed control unavailable')
        seen.add(control.pk)
        item_values=planning.item_values(request.principal,SimpleNamespace(control=control,plan=prototype),config,SimpleNamespace(start=cycle.start,end=cycle.end))
        controls.append(dict(command=config,values={k:getattr(v,'pk',v) for k,v in item_values.items() if k!='created_by'}))
    return planning.freeze(dict(command=body,values=values,controls=controls)),['New plan/control revisions start unresolved; applicability and Met decisions are never copied.']


def source_record(request,source,kind,identity):
    field={'plan':'plan','assessment':'assessment','evidence':'evidence'}[kind]
    link=cycles.active_links(source).filter(**{field+'_id':planning.uid(identity) if kind=='plan' else identity}).first()
    if not link: raise service.Missing('Select an active source-cycle link in this workspace')
    return getattr(link,field),dict(id=str(link.pk),snapshot=link.snapshot)


def carry_item(request,cycle,source,item):
    exact(item,['ref','kind','source_id','options']);ref=string(item['ref'],'item ref',80);kind=item['kind'];options=item['options']
    if not isinstance(kind,str) or kind not in ('plan','assessment','evidence'): raise Invalid('Carry plan, assessment or evidence records only; signed reports remain historical records')
    record,link=source_record(request,source,kind,string(item['source_id'],'source ID',100))
    warnings=[]
    if kind=='plan':
        exact(options,['name','licence_version_ids'])
        current=planning.latest(record)
        if not current: raise Invalid('Source plan has no revision')
        body=dict(organisation_id=str(record.organisation_id),name=options['name'],activity=current.activity,application=current.application,environment=current.environment,
            licence_version_ids=options['licence_version_ids'],controls=[])
        source_items=[]
        for control in record.items.select_related('control').order_by('pk'):
            version=planning.latest(control)
            body['controls'].append(dict(control_id=control.control_id,source_passage_ids=[p['id'] for p in version.source_snapshots],owner_user_id=None,
                cadence='unknown',cadence_basis='',due_date=None,evidence_requests=version.evidence_requests))
            source_items.append(dict(id=str(control.pk),revision=version.revision,snapshot=planning.freeze(version.control_snapshot),sources=version.source_snapshots,requests=version.evidence_requests))
        output,warnings=plan_command(request,cycle,body)
        return dict(ref=ref,kind=kind,source=dict(id=str(record.pk),revision=current.revision,items=source_items,link=link),prepared=output,warnings=warnings)
    if kind=='assessment':
        exact(options,['bindings','source_passage_id','title'])
        bindings=options['bindings']
        allowed={'publication_id','processing_input_id','register_observed_at','response_input_id','response_observed_at'}
        if not isinstance(bindings,dict) or set(bindings)-allowed: raise Invalid('Supply only fresh publication/register/response bindings; control and requirement identity cannot change')
        body=dict(entity=record.entity,application=record.application,environment=record.environment,control=record.control,start=str(cycle.start),end=str(cycle.end),**bindings)
        if record.requirement_key: body['requirement_key']=record.requirement_key
        values=service.case_values(queries,request.principal,body)
        old=m.WorkspaceRequirement.objects.filter(case=record).first();requirement=None
        if options['source_passage_id'] is not None:
            requirement=dict(assessment_id='proposed',source_passage_id=string(options['source_passage_id'],'source passage',200),
                title=options['title'],owner_user_id=None,due_date=None,reason='Reviewed carry-forward creates a fresh, unreviewed requirement')
            candidate=dict(id='proposed',workspace=str(cycle.workspace_id),**values)
            checked=compliance.requirement_values(request.principal,candidate,requirement)
            requirement['checked_source']=checked['source_snapshot']
        elif old: warnings.append('No new requirement was selected; register it separately before evidence review.')
        warnings.append('Fresh assessment/requirement: no facts, reviews, findings, tasks, legal applicability or lifecycle decisions are copied.')
        return planning.freeze(dict(ref=ref,kind=kind,source=dict(id=record.pk,link=link,scope={k:getattr(record,k) for k in ('entity','application','environment','start','end','control','requirement_key')},
            requirement_revision=old.revision if old else None),body=body,values=values,requirement=requirement,warnings=warnings))
    exact(options,['target_requirement_id'])
    evidence=m.Evidence.objects.select_related('blob','case').get(pk=record.pk)
    if evidence.status not in service.PROCESSED or not private_storage.released(evidence) or shared_evidence.superseded(evidence): raise service.Conflict('Carry only current, processed, available, unpurged evidence')
    private_storage.evidence_bytes(evidence,str(cycle.workspace_id))
    target=None
    if options['target_requirement_id'] is not None:
        requirement=compliance.requirement(request.principal,planning.uid(options['target_requirement_id']))
        if not cycles.active_links(cycle).filter(assessment_id=requirement.case_id).exists(): raise Invalid('Link the target requirement assessment to the target cycle first')
        if any(' '.join(getattr(evidence.case,k).split()).casefold()!=' '.join(getattr(requirement.case,k).split()).casefold() for k in ('entity','application','environment')):
            raise Invalid('Historical evidence entity, application or environment differs from the target')
        if requirement.evidence_links.filter(evidence=evidence,revoked_at__isnull=True).exists(): raise service.Conflict('The exact version is already linked to this target requirement')
        target=dict(id=str(requirement.pk),revision=requirement.revision,case_id=requirement.case_id)
    warnings.append('Historical reference only. This does not confirm coverage of the new period or approve any facts.')
    if evidence.case.end<str(cycle.start): warnings.append('Source assessment period ends before the target cycle; fresh period-specific evidence may be needed.')
    return planning.freeze(dict(ref=ref,kind=kind,source=dict(id=evidence.pk,sha256=evidence.digest,version=evidence.seq,filename=evidence.filename,
        scan_revision=evidence.blob.scan_revision,link=link,scope={k:getattr(evidence.case,k) for k in ('entity','application','environment','start','end')}),target=target,warnings=warnings))


def assignment_item(request,cycle,item):
    exact(item,['ref','kind','id','base_revision','owner_user_id']);owner=planning.owner_for(request.principal,item['owner_user_id'])
    if item['kind']=='requirement':
        row=compliance.requirement(request.principal,planning.uid(item['id']))
        if not cycles.active_links(cycle).filter(assessment_id=row.case_id).exists(): raise Invalid('Requirement must belong to a linked target-cycle assessment')
        if type(item['base_revision']) is not int or row.revision!=item['base_revision']: raise service.Conflict('Requirement revision changed')
        source=dict(revision=row.revision,owner_user_id=row.owner_id,case_id=row.case_id,title=row.title)
    elif item['kind']=='planned_control':
        row=m.PlannedControl.objects.select_related('plan__organisation','control').filter(pk=planning.uid(item['id']),plan__organisation__workspace=str(cycle.workspace_id)).first()
        if not row: raise service.Missing('Planned control unavailable')
        if not cycles.active_links(cycle).filter(plan=row.plan).exists(): raise Invalid('Planned control must belong to a linked plan')
        version=planning.latest(row);planning.revision_check(item['base_revision'],version)
        checked=planning.item_values(request.principal,row,dict(owner_user_id=item['owner_user_id'],source_passage_ids=[p['id'] for p in version.source_snapshots],
            cadence=version.cadence,cadence_basis=version.cadence_basis,due_date=str(version.due_date) if version.due_date else None,evidence_requests=version.evidence_requests))
        if checked['control_snapshot']!=version.control_snapshot or checked['source_snapshots']!=version.source_snapshots:
            raise service.Conflict('Refresh changed source/control configuration through the planning API before assigning owners')
        source=dict(revision=version.revision,owner_user_id=version.owner_id,plan_id=str(row.plan_id),plan_revision=planning.latest(row.plan).revision,
            control_snapshot=version.control_snapshot,source_snapshots=version.source_snapshots,cadence=version.cadence,cadence_basis=version.cadence_basis,
            due_date=version.due_date,evidence_requests=version.evidence_requests)
    else: raise Invalid('Assign requirement or planned_control owners only')
    return planning.freeze(dict(command=item,source=source,new_owner_user_id=owner.pk if owner else None,
        warning='New planned-control revisions require fresh applicability review; requirement input reviews can become stale after metadata changes.'))


def preview(request,cycle,source,kind,command):
    cycles.open_cycle(cycle)
    if kind=='setup':
        value,warnings=plan_command(request,cycle,command);return dict(plan=value,warnings=warnings)
    if kind=='carry_forward':
        if not source or source.workspace_id!=cycle.workspace_id or source.pk==cycle.pk or source.end>=cycle.start: raise Invalid('Select an earlier, non-overlapping source cycle in this workspace')
        exact(command,['items']);items=sequence(command['items'],'items');values=[carry_item(request,cycle,source,i) for i in items]
        refs=[v['ref'] for v in values]
        identities=[(i['kind'],i['source_id'],i['options'].get('target_requirement_id') if i['kind']=='evidence' else None) for i in items]
        if len(set(identities))!=len(identities): raise Invalid('Select each carry-forward source once')
    else:
        exact(command,['items']);items=sequence(command['items'],'items',100);values=[assignment_item(request,cycle,i) for i in items]
        refs=[string(v['command']['ref'],'item ref',80) for v in values]
        identities=[(i['kind'],str(i['id'])) for i in items]
        if len(set(identities))!=len(identities): raise Invalid('Select each assignment target once')
    if len(set(refs))!=len(refs): raise Invalid('Use unique item refs')
    return dict(items=values)


def serialise(row):
    if fp(row.payload)!=row.sha256 or row.result and fp(row.result)!=row.result_sha256: raise service.Conflict('Preparation integrity check failed')
    if (row.payload.get('workspace_id')!=str(row.workspace_id) or row.payload.get('cycle',{}).get('id')!=str(row.cycle_id)
            or row.payload.get('proposed_by_user_id')!=row.created_by_id or row.payload.get('kind')!=row.kind
            or (row.payload.get('source_cycle') or {}).get('id')!=(str(row.source_cycle_id) if row.source_cycle_id else None)):
        raise service.Conflict('Preparation scope or author binding changed')
    return dict(id=str(row.pk),kind=row.kind,status=row.status,revision=row.revision,sha256=row.sha256,payload=row.payload,result=row.result,
        created_by_user_id=row.created_by_id,reviewed_by_user_id=row.reviewed_by_id,expires_at=row.expires_at,
        history=list(row.events.order_by('revision').values('revision','action','actor_id','reason','data','created_at')))


@api('GET','POST')
def proposals(request,cid,kind):
    person=member(request);cycle=cycles.cycle_for(request,cid)
    if request.method=='GET':
        limit,offset=cycles.page(request);rows=m.CyclePreparation.objects.filter(workspace=person.workspace,cycle=cycle,kind=kind).order_by('-created_at','pk')
        return dict(count=rows.count(),proposals=[serialise(r) for r in rows[offset:offset+limit]])
    if person.role=='viewer': raise PermissionError('Contributor or reviewer required to propose setup work')
    body=document(request);exact(body,['base_cycle_revision','source_cycle_id','command','reason'])
    source=cycles.cycle_for(request,planning.uid(body['source_cycle_id'])) if body['source_cycle_id'] is not None else None
    if kind!='carry_forward' and source: raise Invalid('source_cycle_id is only for carry-forward')
    key=string(request.headers.get('Idempotency-Key'),'Idempotency-Key',100);request_hash=fp(dict(kind=kind,cycle_id=str(cid),body=body))
    previous=m.CyclePreparation.objects.filter(workspace=person.workspace,request_key=key).first()
    if previous:
        if previous.request_hash!=request_hash: raise service.Conflict('Idempotency key already used for different preparation')
        return serialise(previous)
    if type(body['base_cycle_revision']) is not int or cycle.revision!=body['base_cycle_revision']: raise service.Conflict('Cycle revision changed')
    value=preview(request,cycle,source,kind,body['command']);reason=string(body['reason'],'proposal reason',2000)
    payload=planning.freeze(dict(schema='cycle-preparation/1',workspace_id=str(person.workspace_id),cycle=cycles.data(cycle),
        source_cycle=cycles.data(source) if source else None,proposed_by_user_id=request.user.pk,kind=kind,command=body['command'],preview=value))
    if len(service.canonical(payload).encode())>2*1024*1024: raise Invalid('Preparation exceeds 2 MiB; select a smaller batch')
    try:
        with transaction.atomic():
            row=m.CyclePreparation.objects.create(workspace=person.workspace,cycle=cycle,source_cycle=source,kind=kind,payload=payload,sha256=fp(payload),
                request_key=key,request_hash=request_hash,created_by=request.user,expires_at=timezone.now()+timedelta(hours=24))
            record(request,row,'proposed',reason,dict(sha256=row.sha256))
    except IntegrityError:
        row=m.CyclePreparation.objects.filter(workspace=person.workspace,request_key=key).first()
        if not row or row.request_hash!=request_hash: raise service.Conflict('Preparation changed concurrently') from None
    return serialise(row)


def make_plan(request,cycle,value):
    body=value['command'];org=company(request,body['organisation_id']);plan=m.CompliancePlan.objects.create(organisation=org,created_by=request.principal['actor'])
    planning.save_plan(request.principal,plan,dict(body,start=str(cycle.start),end=str(cycle.end)),0);planning.audit(request.principal,plan.pk,'plan_created')
    items=[]
    for config in body['controls']:
        item=m.PlannedControl.objects.create(plan=plan,control_id=config['control_id']);planning.save_item(request.principal,item,config,0);planning.audit(request.principal,item.pk,'planned_control_added');items.append(str(item.pk))
    target,snapshot=cycles.target(request,cycle,'plan',str(plan.pk));cycles.attach(request,cycle,'plan',target,snapshot,cycle.revision,'Reviewed setup/carry-forward creates a fresh unresolved plan')
    return dict(plan_id=str(plan.pk),planned_control_ids=items,applicability='unresolved',legal_review='pending')


def apply_item(request,cycle,item,reason,progress=None):
    if item['kind']=='plan': return make_plan(request,cycle,item['prepared'])
    if item['kind']=='assessment':
        created=service.create_case(queries,request.principal,item['body']);case=m.Assessment.objects.get(pk=created['id'])
        record,snapshot=cycles.target(request,cycle,'assessment',case.pk);cycles.attach(request,cycle,'assessment',record,snapshot,cycle.revision,reason)
        result=dict(assessment_id=case.pk,requirement_id=None,legal_review='pending')
        if item['requirement']:
            body={k:v for k,v in item['requirement'].items() if k!='checked_source'};body['assessment_id']=case.pk
            requirement=compliance.create_requirement(request.principal,service.get_case(queries,request.principal,case.pk),body);result['requirement_id']=str(requirement.pk)
        return result
    evidence=m.Evidence.objects.select_related('case','blob').get(pk=item['source']['id'])
    if not cycles.active_links(cycle).filter(evidence=evidence).exists():
        record,snapshot=cycles.target(request,cycle,'evidence',evidence.pk);cycles.attach(request,cycle,'evidence',record,snapshot,cycle.revision,reason)
    if item['target']:
        requirement=compliance.requirement(request.principal,planning.uid(item['target']['id']))
        if progress is None: progress={}
        compliance.revision(requirement,{'base_revision':progress.get(str(requirement.pk),item['target']['revision'])})
        compliance.link_evidence(request.principal,requirement,evidence,reason);progress[str(requirement.pk)]=requirement.revision
    return dict(evidence_id=evidence.pk,sha256=evidence.digest,historical_reference_only=True,target_requirement_id=item['target']['id'] if item['target'] else None)


def assign(request,item,reason):
    command=item['command'];owner=planning.owner_for(request.principal,command['owner_user_id'])
    if command['kind']=='requirement':
        row=compliance.requirement(request.principal,planning.uid(command['id']))
        compliance.revision(row,{'base_revision':command['base_revision']})
        compliance.advance(row,request.principal,'owner_assigned',reason,dict(previous_owner_user_id=row.owner_id,new_owner_user_id=owner.pk if owner else None),owner_id=owner.pk if owner else None)
        return dict(kind='requirement',id=str(row.pk),revision=row.revision)
    row=m.PlannedControl.objects.select_related('plan__organisation','control').get(pk=planning.uid(command['id']))
    version=planning.latest(row);body=dict(source_passage_ids=[p['id'] for p in version.source_snapshots],owner_user_id=command['owner_user_id'],cadence=version.cadence,
        cadence_basis=version.cadence_basis,due_date=str(version.due_date) if version.due_date else None,evidence_requests=version.evidence_requests)
    planning.save_item(request.principal,row,body,command['base_revision']);planning.audit(request.principal,row.pk,'planned_control_owner_assigned')
    return dict(kind='planned_control',id=str(row.pk),revision=planning.latest(row).revision,applicability='unresolved')


@api('GET','POST')
def detail(request,pid):
    person=member(request,request.method=='POST');row=m.CyclePreparation.objects.select_related('cycle','source_cycle').filter(pk=pid,workspace=person.workspace).first()
    if not row: raise service.Missing('Preparation unavailable')
    data=serialise(row)
    if request.method=='GET': return data
    body=document(request);exact(body,['base_revision','sha256','action','accept_refs','acknowledge_warnings','reason'])
    if type(body['base_revision']) is not int or body['base_revision']!=row.revision or body['sha256']!=row.sha256: raise service.Conflict('Review the exact preparation revision and hash')
    if row.status!='proposed' or row.expires_at<=timezone.now(): raise service.Conflict('Preparation is no longer reviewable; create a fresh proposal')
    if row.created_by_id==request.user.pk: raise PermissionError('An independent native reviewer must approve or reject the proposal')
    if body['action'] not in ('approve','reject') or type(body['acknowledge_warnings']) is not bool: raise Invalid('Choose approve/reject and explicitly acknowledge warnings')
    reason=string(body['reason'],'review reason',2000);result={}
    if body['action']=='approve':
        if body['acknowledge_warnings'] is not True: raise Invalid('Review and acknowledge period, applicability and source warnings')
        if row.cycle.revision!=row.payload['cycle']['revision'] or row.cycle.state!='active': raise service.Conflict('Target cycle changed; create a fresh proposal')
        try: value=preview(request,row.cycle,row.source_cycle,row.kind,row.payload['command'])
        except (Invalid,service.Missing,service.Gone) as exc: raise service.Conflict('Preparation inputs are no longer eligible; create a fresh proposal: '+str(exc)) from None
        if fp(value)!=fp(row.payload['preview']): raise service.Conflict('Source records, members, bindings or configuration changed; create a fresh proposal')
        if row.source_cycle and row.source_cycle.revision!=row.payload['source_cycle']['revision']: raise service.Conflict('Source cycle changed')
        if row.kind=='setup':
            if body['accept_refs']!=['setup']: raise Invalid('Approve the setup ref explicitly')
            selected=['setup']
        else:
            refs={i['ref'] if row.kind=='carry_forward' else i['command']['ref'] for i in value['items']};selected=sequence(body['accept_refs'],'accept_refs',100)
            if any(not isinstance(i,str) for i in selected) or len(set(selected))!=len(selected) or set(selected)-refs: raise Invalid('Select unique existing proposal refs')
            if row.kind=='owner_assignment' and set(selected)!=refs: raise Invalid('Bulk assignment approves the entire reviewed batch atomically')
    else:
        if body['accept_refs']!=[]: raise Invalid('Rejected proposals must have empty accept_refs')
        selected=[];value=None
    if not m.CyclePreparation.objects.filter(pk=row.pk,revision=row.revision,status='proposed').update(revision=F('revision')+1,status='applied' if selected else 'rejected',reviewed_by=request.user): raise service.Conflict('Preparation changed')
    if selected:
        if row.kind=='setup': result=make_plan(request,row.cycle,value['plan'])
        elif row.kind=='carry_forward':
            progress={};result={i['ref']:apply_item(request,row.cycle,i,reason,progress) for i in value['items'] if i['ref'] in selected}
        else:
            result={i['command']['ref']:assign(request,i,reason) for i in value['items']}
            cycles.advance(row.cycle,row.cycle.revision);cycles.event(request,row.cycle,'owners_assigned',reason,dict(preparation_id=str(row.pk),result=result))
    row.refresh_from_db();row.result=planning.freeze(dict(accepted_refs=selected,records=result));row.result_sha256=fp(row.result);row.save(update_fields=['result','result_sha256'])
    record(request,row,'applied' if selected else 'rejected',reason,dict(proposal_sha256=row.sha256,result_sha256=row.result_sha256))
    return serialise(row)
