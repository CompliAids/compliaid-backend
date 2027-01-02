"""Fictional native setup and explicitly reviewed cycle-to-cycle reuse."""
from uuid import uuid4
from datetime import timedelta
from django.test import TestCase,override_settings
from django.utils import timezone
from pypdf import PdfReader
from backend import models as m,planning,library,service,private_storage,compliance,retention,cycle_preparation
from backend.db import queries
from .test_audit_cycles import CycleFixture


@override_settings(LOCAL_DEV=False,PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CyclePreparationTests(CycleFixture,TestCase):
    def setUp(self):
        super().setUp()
        path=next((library.ROOT/'library/PDFs').glob('B02_*.pdf'));pdf=PdfReader(path)
        edition=m.Edition.objects.create(hash=planning.B02,title='CBN fictional-workflow source',ids='B02',format='.pdf',quality='research_copy',original=path.read_bytes())
        for locator,page in (('III.1.1.b',34),('page:5',5)):
            m.Passage.objects.create(id=planning.B02+'/'+locator,edition=edition,page=page,locator=locator,text=pdf.pages[page-1].extract_text(),quality='extracted')
        m.ProvisionHistory.objects.create(series='B02.III.1.1.b',start_date='2024-07-01',passage_id=planning.B02+'/III.1.1.b',date_basis_id=planning.B02+'/page:5',recorded_by='fixture',rationale='Fictional historical mapping')
        control=m.Control.objects.create(id='C08',title='Periodic access review',mapping='B02',owner_evidence='Roster and decisions',procedure='Review source-linked coverage')
        self.user=dict(workspace=str(self.workspace.pk),actor='user:'+str(self.owner.pk),role='reviewer')
        self.version.company_snapshot=planning.profile_snapshot(self.org);self.version.save(update_fields=['company_snapshot'])
        self.item=m.PlannedControl.objects.create(plan=self.plan,control=control)
        planning.save_item(self.user,self.item,self.config(),0)
        m.ApplicabilityDecision.objects.create(plan_revision=self.version,item_revision=planning.latest(self.item),outcome='applies',rationale='Fictional historical decision',reviewer_qualification='Fixture only',reviewed_by='fixture')
        blob=private_storage.store(self.workspace.pk,b'fictional evidence','fixture');private_storage.verify_available(blob,'fixture')
        self.evidence.blob=blob;self.evidence.original=b'';self.evidence.status='ready_for_review';self.evidence.save()
        m.Exhibit.objects.create(version=self.evidence,locator='line:1',body='fictional evidence')
        body=dict(assessment_id=self.case.pk,source_passage_id=planning.B02+'/III.1.1.b',title='Review access',owner_user_id=self.owner.pk,due_date='2026-06-30',reason='Fictional requirement')
        self.requirement=compliance.create_requirement(self.user,service.get_case(queries,self.user,self.case.pk),body)
        self.link('plan',self.plan.pk);self.link('assessment',self.case.pk);self.link('evidence',self.evidence.pk)
        self.target=self.call('',dict(name='FY 2027',start='2027-01-01',end='2027-12-31',reason='New review period'),'POST')

    def config(self):
        return dict(control_id='C08',source_passage_ids=[planning.B02+'/III.1.1.b',planning.B02+'/page:5'],owner_user_id=self.owner.pk,
            cadence='quarterly',cadence_basis='Customer reviewed policy',due_date='2026-06-30',evidence_requests=['Current complete roster','Independent dated review decisions'])

    def setup(self):
        config=self.config();config.update(owner_user_id=None,cadence='unknown',cadence_basis='',due_date=None)
        return dict(organisation_id=str(self.org.pk),name='Next cycle plan',activity='Fictional banking',application='Settlement',environment='test',licence_version_ids=[],controls=[config])

    def propose(self,kind,command,cycle=None,client=None,key=None,status=200):
        cycle=cycle or self.target;stored=m.AuditCycle.objects.get(pk=cycle['id'])
        return self.api('/v1/audit-cycles/'+cycle['id']+'/'+{'setup':'setup-proposals','carry':'carry-forward-proposals','owners':'owner-assignment-proposals'}[kind],
            dict(base_cycle_revision=stored.revision,source_cycle_id=self.cycle['id'] if kind=='carry' else None,command=command,reason='Reviewed fictional preparation request'),
            'POST',client=client or self.cc,key=key or uuid4().hex,status=status)

    def decide(self,proposal,refs,action='approve',client=None,status=200):
        return self.api('/v1/cycle-preparations/'+proposal['id'],dict(base_revision=proposal['revision'],sha256=proposal['sha256'],action=action,
            accept_refs=refs,acknowledge_warnings=True,reason='Independent human review of exact sources, scope and warnings'),'POST',client=client or self.rc,status=status)

    def carry(self,kind,identity,options):
        return dict(items=[dict(ref='chosen',kind=kind,source_id=str(identity),options=options)])

    def test_setup_proposal_creates_no_records_until_independent_review(self):
        before=m.CompliancePlan.objects.count();proposal=self.propose('setup',self.setup())
        self.assertEqual(m.CompliancePlan.objects.count(),before)
        self.decide(proposal,['setup'],client=self.cc,status=403)
        approved=self.decide(proposal,['setup']);plan=m.CompliancePlan.objects.get(pk=approved['result']['records']['plan_id'])
        self.assertEqual(planning.latest(plan).start.isoformat(),'2027-01-01')
        self.assertFalse(m.ApplicabilityDecision.objects.filter(item_revision__item__plan=plan).exists())
        self.assertEqual(approved['result']['records']['legal_review'],'pending')
        self.assertTrue(m.AuditCycleLink.objects.filter(cycle_id=self.target['id'],plan=plan,revoked_at=None).exists())
        self.decide(proposal,['setup'],status=409)

    def test_discovery_and_prerequisites_supply_labels_and_existing_api_bindings(self):
        result=self.api('/v1/workspace-setup/discovery?audit_cycle_id='+self.target['id']+'&organisation_id='+str(self.org.pk))
        self.assertEqual(result['organisations'][0]['profile']['legal_name'],'Fictional bank')
        self.assertEqual(result['controls'][0]['indexed_source_choices'][0]['edition_sha256'],planning.B02)
        self.assertTrue(result['controls'][0]['selection_is_not_applicability'])
        self.assertEqual(result['existing_apis']['assessments'],'/v1/assessments')
        status=self.api('/v1/audit-cycles/'+self.target['id']+'/setup-status?organisation_id='+str(self.org.pk))
        self.assertTrue(status['prerequisites']['company_profile']);self.assertFalse(status['prerequisites']['plan_created'])

    def test_setup_rejects_duplicate_controls_invalid_dates_and_cross_tenant_organisation(self):
        body=self.setup();body['controls']*=2;self.propose('setup',body,status=400)
        body=self.setup();body['controls'][0]['control_id']=[];self.propose('setup',body,status=400)
        body=self.setup();body['controls'][0]['due_date']='2026-06-30';self.propose('setup',body,status=400)
        foreign=m.Organisation.objects.create(workspace=str(self.foreign.pk),created_by='foreign');body=self.setup();body['organisation_id']=str(foreign.pk)
        self.propose('setup',body,status=404)

    def test_stale_company_snapshot_and_cycle_revision_block_approval(self):
        proposal=self.propose('setup',self.setup());profile=self.org.profiles.first()
        profile.legal_name='Changed entity';profile.save(update_fields=['legal_name'])
        self.decide(proposal,['setup'],status=409)
        self.assertEqual(m.CompliancePlan.objects.count(),1)
        proposal=self.propose('setup',self.setup())
        m.AuditCycle.objects.filter(pk=self.target['id']).update(revision=99)
        self.decide(proposal,['setup'],status=409)

    def test_carry_plan_keeps_sources_but_resets_owner_schedule_and_applicability(self):
        proposal=self.propose('carry',self.carry('plan',self.plan.pk,dict(name='Fresh 2027 plan',licence_version_ids=[])))
        result=self.decide(proposal,['chosen']);plan=m.CompliancePlan.objects.get(pk=result['result']['records']['chosen']['plan_id'])
        config=planning.latest(plan.items.get());self.assertIsNone(config.owner_id);self.assertIsNone(config.due_date)
        self.assertEqual(config.cadence,'unknown');self.assertEqual(config.evidence_requests,self.config()['evidence_requests'])
        self.assertFalse(m.ApplicabilityDecision.objects.filter(item_revision__item__plan=plan).exists())
        self.assertEqual(m.ApplicabilityDecision.objects.filter(item_revision__item=self.item).count(),1)

    def test_carry_assessment_creates_fresh_separate_requirement_without_facts_or_met(self):
        old=m.RequirementLifecycleDecision.objects.create(requirement=self.requirement,revision=1,from_status='not_started',status='met',actor=self.owner,
            reason='Fictional historical lifecycle record',input_sha256='a'*64,snapshot={})
        proposal=self.propose('carry',self.carry('assessment',self.case.pk,dict(bindings={},source_passage_id=planning.B02+'/III.1.1.b',title='New period access review')))
        result=self.decide(proposal,['chosen'])['result']['records']['chosen'];case=m.Assessment.objects.get(pk=result['assessment_id'])
        self.assertNotEqual(case.pk,self.case.pk);self.assertEqual(case.start,'2027-01-01')
        self.assertFalse(m.Confirmation.objects.filter(case=case).exists());self.assertFalse(m.Run.objects.filter(case=case).exists())
        self.assertFalse(m.RequirementReview.objects.filter(requirement_id=result['requirement_id']).exists())
        self.assertFalse(m.RequirementLifecycleDecision.objects.filter(requirement_id=result['requirement_id']).exists())
        self.assertEqual(m.RequirementLifecycleDecision.objects.get(pk=old.pk).status,'met')

    def test_carry_evidence_links_exact_original_as_historical_without_confirming_facts(self):
        proposal=self.propose('carry',self.carry('evidence',self.evidence.pk,dict(target_requirement_id=None)))
        self.assertTrue(proposal['payload']['preview']['items'][0]['warnings'])
        result=self.decide(proposal,['chosen'])['result']['records']['chosen']
        self.assertEqual(result['sha256'],self.evidence.digest);self.assertTrue(result['historical_reference_only'])
        self.assertEqual(m.Evidence.objects.count(),1);self.assertFalse(m.Confirmation.objects.exists())

    def test_source_link_revocation_and_superseded_or_held_evidence_block_reuse(self):
        proposal=self.propose('carry',self.carry('evidence',self.evidence.pk,dict(target_requirement_id=None)))
        blob=self.evidence.blob;blob.state='held';blob.save(update_fields=['state'])
        self.decide(proposal,['chosen'],status=409)
        self.propose('carry',self.carry('evidence',self.evidence.pk,dict(target_requirement_id=None)),status=409)
        blob.state='clean';blob.save(update_fields=['state'])
        m.Evidence.objects.create(id=uuid4().hex,case=self.case,filename=self.evidence.filename,seq=2,digest='b'*64,original=b'newer',status='quarantined',actor='fixture')
        self.propose('carry',self.carry('evidence',self.evidence.pk,dict(target_requirement_id=None)),status=409)

    def test_source_cycle_must_be_earlier_and_in_same_workspace(self):
        self.propose('carry',self.carry('plan',self.plan.pk,dict(name='Wrong direction',licence_version_ids=[])),cycle=self.cycle,status=400)
        proposal=self.propose('carry',self.carry('plan',self.plan.pk,dict(name='New plan',licence_version_ids=[])))
        m.AuditCycle.objects.filter(pk=self.cycle['id']).update(revision=99)
        self.decide(proposal,['chosen'],status=409)

    def assignments(self):
        return dict(items=[dict(ref='requirement',kind='requirement',id=str(self.requirement.pk),base_revision=self.requirement.revision,owner_user_id=self.contributor.pk),
            dict(ref='plan',kind='planned_control',id=str(self.item.pk),base_revision=planning.latest(self.item).revision,owner_user_id=self.contributor.pk)])

    def test_bulk_assignment_requires_independent_complete_batch_and_preserves_history(self):
        proposal=self.propose('owners',self.assignments(),cycle=self.cycle)
        self.decide(proposal,['requirement'],status=400)
        result=self.decide(proposal,['requirement','plan'])
        self.requirement.refresh_from_db();self.assertEqual(self.requirement.owner_id,self.contributor.pk)
        self.assertEqual(planning.latest(self.item).owner_id,self.contributor.pk)
        self.assertEqual(self.requirement.revision,2);self.assertEqual(self.requirement.events.last().action,'owner_assigned')
        self.assertEqual(planning.latest(self.item).revision,2)
        self.assertEqual(m.ApplicabilityDecision.objects.filter(item_revision__item=self.item).count(),1)
        self.assertEqual(result['status'],'applied')

    def test_bulk_assignment_is_stale_if_any_target_changes_and_never_partially_updates(self):
        proposal=self.propose('owners',self.assignments(),cycle=self.cycle)
        m.WorkspaceRequirement.objects.filter(pk=self.requirement.pk).update(revision=2)
        self.decide(proposal,['requirement','plan'],status=409)
        self.assertEqual(planning.latest(self.item).revision,1)
        self.requirement.refresh_from_db();self.assertEqual(self.requirement.owner_id,self.owner.pk)

    def test_inactive_and_cross_workspace_owners_and_duplicate_targets_are_rejected(self):
        body=self.assignments();body['items'][0]['owner_user_id']=self.outsider.pk;self.propose('owners',body,cycle=self.cycle,status=400)
        body=self.assignments();body['items'].append(body['items'][0]);self.propose('owners',body,cycle=self.cycle,status=400)
        body=self.assignments();body['items'][0]['base_revision']=True;self.propose('owners',body,cycle=self.cycle,status=409)
        proposal=self.propose('owners',self.assignments(),cycle=self.cycle)
        m.Membership.objects.filter(workspace=self.workspace,user=self.contributor).update(active=False)
        self.decide(proposal,['requirement','plan'],status=409)

    def test_permissions_tenant_isolation_integrity_expiry_and_rejection(self):
        self.propose('setup',self.setup(),client=self.vc,status=403)
        proposal=self.propose('setup',self.setup())
        self.api('/v1/cycle-preparations/'+proposal['id'],client=self.xc,workspace=self.foreign.pk,status=404)
        self.decide(proposal,[],action='reject');self.decide(proposal,['setup'],status=409)
        proposal=self.propose('setup',self.setup());m.CyclePreparation.objects.filter(pk=proposal['id']).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.decide(proposal,['setup'],status=409)
        proposal=self.propose('setup',self.setup());stored=m.CyclePreparation.objects.get(pk=proposal['id']);stored.payload['command']['name']='Tampered';stored.save(update_fields=['payload'])
        self.api('/v1/cycle-preparations/'+proposal['id'],status=409)

    def test_proposal_idempotency_and_closed_cycle_fence(self):
        key='same-request';body=self.setup();first=self.propose('setup',body,key=key);second=self.propose('setup',body,key=key)
        self.assertEqual(first['id'],second['id'])
        body['name']='Changed';self.propose('setup',body,key=key,status=409)
        m.AuditCycle.objects.filter(pk=self.target['id']).update(state='closed')
        self.decide(first,['setup'],status=409)

    def test_recent_authentication_required_for_approval(self):
        from unittest.mock import patch
        proposal=self.propose('setup',self.setup())
        with override_settings(SECURITY_ENFORCE_REAUTH=True),patch('backend.security.recent',return_value=False): self.decide(proposal,['setup'],status=403)

    def test_separate_requirements_can_reuse_the_same_historical_original(self):
        targets=[]
        target=m.AuditCycle.objects.get(pk=self.target['id'])
        from backend import audit_cycles
        request=type('Request',(),dict(principal=self.user))()
        for label in ('First','Second'):
            body=dict(entity=self.case.entity,application=self.case.application,environment=self.case.environment,start=str(target.start),end=str(target.end),control='C08')
            new=service.create_case(queries,self.user,body);case=service.get_case(queries,self.user,new['id'])
            requirement=compliance.create_requirement(self.user,case,dict(assessment_id=new['id'],source_passage_id=planning.B02+'/III.1.1.b',title=label,owner_user_id=None,due_date=None,reason='Separate fresh requirement'))
            record,snapshot=audit_cycles.target(request,target,'assessment',new['id']);audit_cycles.attach(request,target,'assessment',record,snapshot,target.revision,'Explicit target scope')
            targets.append(requirement)
        command=dict(items=[dict(ref=str(index),kind='evidence',source_id=self.evidence.pk,options=dict(target_requirement_id=str(row.pk))) for index,row in enumerate(targets)])
        proposal=self.propose('carry',command);self.decide(proposal,['0','1'])
        self.assertEqual(m.RequirementEvidenceLink.objects.filter(requirement__in=targets,evidence=self.evidence).count(),2)
        self.assertFalse(m.RequirementReview.objects.filter(requirement__in=targets).exists())
        self.assertEqual(m.Evidence.objects.count(),1)
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[self.evidence.pk],export_ids=[]))
        self.assertEqual(preview['targets'][0]['references']['cycle_preparations'][0]['id'],proposal['id'])

    def test_source_revocation_and_owner_only_source_changes_are_fenced(self):
        proposal=self.propose('carry',self.carry('evidence',self.evidence.pk,dict(target_requirement_id=None)))
        m.AuditCycleLink.objects.filter(cycle_id=self.cycle['id'],evidence=self.evidence,revoked_at=None).update(revoked_at=timezone.now())
        self.decide(proposal,['chosen'],status=409)
        m.Passage.objects.filter(pk=planning.B02+'/III.1.1.b').update(text='Changed source text after the planned revision')
        self.propose('owners',self.assignments(),cycle=self.cycle,status=409)

    def test_delegated_access_cannot_read_or_approve_company_setup(self):
        proposal=self.propose('setup',self.setup())
        grant=m.AccessGrant.objects.create(workspace=self.workspace,grantee=self.reviewer,kind='partner',status='active',permissions=['workspace.read','planning.read'],scope={'workspace':True},
            starts_at=timezone.now(),expires_at=timezone.now()+timedelta(hours=1),reason='Fictional delegated access',reference='Fixture',created_by=self.owner,approved_by=self.owner,accepted_at=timezone.now())
        self.api('/v1/cycle-preparations/'+proposal['id'],client=self.rc,grant=grant.pk,status=403)
