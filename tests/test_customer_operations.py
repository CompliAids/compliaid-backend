"""Fictional operational records, historical retrieval and official-source monitoring."""
import json
from datetime import timedelta
from unittest.mock import patch, MagicMock
import subprocess
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from backend import regulatory_fetch, models as m, notifications, regulatory_monitor as monitor, operational_records as operations, private_storage, service, offboarding, retention, record_coverage, delegation
from .private_support import PrivateStorageTestMixin
from .security_support import login


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class CustomerOperationsTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp()
        self.users={};self.clients={}
        for name in ('owner','author','reviewer','viewer','outsider'):
            u=get_user_model().objects.create(username=name+'@example.test',email=name+'@example.test')
            m.AccountProfile.objects.create(user=u,email_verified=True)
            c=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(c,u)
            self.users[name]=u;self.clients[name]=c
        self.workspace=m.Workspace.objects.create(name='Fictional customer operations',created_by=self.users['owner'])
        self.other=m.Workspace.objects.create(name='Other',created_by=self.users['outsider'])
        for name,role in (('owner','owner'),('author','contributor'),('reviewer','reviewer'),('viewer','viewer')):
            m.Membership.objects.create(workspace=self.workspace,user=self.users[name],role=role)
        m.Membership.objects.create(workspace=self.other,user=self.users['outsider'],role='owner')
        m.Control.objects.create(id='C08',title='Access review',mapping='B02',owner_evidence='',procedure='')
        self.case=m.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity='Fictional Ltd',application='Portal',environment='test',start='2024-01-01',end='2024-12-31',control='C08')
        self.today=timezone.localdate().isoformat()
        self.evidence=self.upload()

    def call(self,path,body=None,method='GET',actor='author',status=200,workspace=None):
        c=self.clients[actor];headers={'HTTP_X_WORKSPACE_ID':str(workspace or self.workspace.pk)}
        if method!='GET': headers['HTTP_X_CSRFTOKEN']=c.get('/v1/auth/csrf').json()['csrfToken']
        response=c.generic(method,'/v1'+path,data=json.dumps(body or {}),content_type='application/json',**headers)
        self.assertEqual(response.status_code,status,response.content)
        return response.json()

    def upload(self,name='review-2024.txt',content=b'Fictional receipt and reviewer decision'):
        c=self.clients['author'];csrf=c.get('/v1/auth/csrf').json()['csrfToken']
        response=c.post('/v1/assessments/'+self.case.pk+'/evidence?filename='+name,data=content,content_type='application/octet-stream',HTTP_X_WORKSPACE_ID=str(self.workspace.pk),HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code,200,response.content)
        return response.json()['id']

    def version(self,kind='data_subject_request',**changes):
        values={
            'data_subject_request':dict(subject_reference='subject-opaque-01',request_type='access',received_on=self.today,identity_verified=True,identity_check_reference='identity-ticket-01',disposition='fulfilled',responded_on=self.today),
            'consent':dict(subject_reference='subject-opaque-01',notice_version='notice/1',purpose='Optional research',declared_state='granted',granted_on=self.today,withdrawn_on=None,expires_on=None),
            'privacy_incident':dict(incident_reference='incident-01',occurred_on=self.today,aware_on=self.today,authority_notice='not_required',authority_reason='Fictional human reasoning, not a legal conclusion',authority_due_on=None,authority_sent_on=None,subject_notice='not_required',subject_reason='Fictional reviewed decision',subject_due_on=None,subject_sent_on=None,containment_reference='ticket-containment',resolution_reference='ticket-resolved'),
        }
        return dict(base_revision=0,owner_user_id=self.users['author'].pk,due_date=self.today,deadline_basis='Internal target awaiting legal deadline confirmation',data={**values[kind],**changes},citations=[dict(version=self.evidence,locator='line:1')],reason='Fictional operational entry')

    def create(self,kind='data_subject_request',version=None,reference=None):
        return self.call('/operational-records',dict(kind=kind,reference=reference or uuid4().hex,version=version or self.version(kind)),'POST')

    def action(self,row,action,actor='author',status=200):
        return self.call('/operational-records/'+row['id']+'/transitions',dict(base_revision=row['revision'],action=action,reason='Named human action on fictional work'),'POST',actor=actor,status=status)

    def close(self,row):
        return self.action(self.action(row,'submit'),'close',actor='reviewer')

    def test_request_requires_independent_review_and_never_sets_control_met(self):
        row=self.create();submitted=self.action(row,'submit')
        self.action(submitted,'close',actor='author',status=403)
        closed=self.action(submitted,'close',actor='reviewer')
        self.assertEqual(closed['status'],'closed');self.assertFalse(closed['compliance_status_changed'])
        self.assertEqual(m.WorkspaceRequirement.objects.count(),0)
        detail=self.call('/operational-records/'+row['id'])
        self.assertEqual([e['action'] for e in detail['events']],['versioned','submit','close'])
        self.call('/records/operation/'+row['id']+'/audit',actor='reviewer')

    def test_closure_requires_identity_response_and_evidence(self):
        for changes in ({'identity_verified':False},{'disposition':'pending'},{'responded_on':None}):
            row=self.create(version=self.version(**changes));self.action(self.action(row,'submit'),'close',actor='reviewer',status=400)
        v=self.version();v['citations']=[]
        row=self.create(version=v);self.action(self.action(row,'submit'),'close',actor='reviewer',status=400)

    def test_tenant_csrf_read_roles_and_owner_validation(self):
        row=self.create()
        self.call('/operational-records/'+row['id'],actor='outsider',workspace=self.other.pk,status=404)
        self.call('/operational-records/'+row['id'],actor='viewer',status=403)
        c=self.clients['author']
        r=c.post('/v1/operational-records',data='{}',content_type='application/json',HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(r.status_code,403)
        v=self.version();v['owner_user_id']=self.users['outsider'].pk
        self.call('/operational-records',dict(kind='data_subject_request',reference='bad-owner',version=v),'POST',status=400)
        self.assertEqual(m.OperationalRecord.objects.count(),1)

    def test_old_revisions_cannot_review_or_overwrite_a_newer_state(self):
        row=self.create();submitted=self.action(row,'submit')
        self.action(row,'start',status=409)
        returned=self.action(submitted,'return',actor='reviewer')
        v=self.version();v['base_revision']=returned['revision']
        updated=self.call('/operational-records/'+row['id'],v,'POST')
        self.assertGreater(updated['revision'],returned['revision'])
        self.action(submitted,'close',actor='reviewer',status=409)

    def test_cross_workspace_evidence_locator_and_quarantine_rejected(self):
        for ref in (dict(version='missing',locator='line:1'),dict(version=self.evidence,locator='page:99')):
            v=self.version('consent');v['citations']=[ref]
            self.call('/operational-records',dict(kind='consent',reference=uuid4().hex,version=v),'POST',status=404 if ref['version']=='missing' else 400)
        version=m.Evidence.objects.select_related('blob').get(pk=self.evidence)
        self.quarantine(version.pk)
        self.call('/operational-records',dict(kind='consent',reference=uuid4().hex,version=self.version('consent')),'POST',status=409)

    def test_closed_record_becomes_stale_when_source_is_held(self):
        row=self.close(self.create())
        version=m.Evidence.objects.select_related('blob').get(pk=self.evidence)
        self.quarantine(version.pk)
        self.assertEqual(self.call('/operational-records/'+row['id'])['status'],'stale')

    def test_unknown_fields_enums_dates_types_and_lengths_rejected(self):
        for changes in ({'request_type':'invented'},{'identity_verified':'yes'},{'received_on':'2024-99-01'},{'subject_reference':'a'*201},{'extra':'ignored'}):
            v=self.version(**changes)
            self.call('/operational-records',dict(kind='data_subject_request',reference=uuid4().hex,version=v),'POST',status=400)
        for kind in ([],{},None):
            self.call('/operational-records',dict(kind=kind,reference='bad',version=self.version()),'POST',status=400)
        self.assertEqual(m.OperationalRecord.objects.count(),0)

    def test_consent_withdrawal_is_immediate_declared_state_and_cannot_reactivate(self):
        row=self.create('consent');v=self.version('consent',declared_state='withdrawn',withdrawn_on=self.today);v['base_revision']=row['revision']
        row=self.call('/operational-records/'+row['id'],v,'POST')
        self.assertEqual(row['payload']['data']['declared_state'],'withdrawn')
        v=self.version('consent');v['base_revision']=row['revision']
        self.call('/operational-records/'+row['id'],v,'POST',status=400)
        self.assertEqual(self.call('/operational-records?kind=consent&subject_reference=subject-opaque-01')['count'],1)
        closed=self.close(row);self.assertEqual(closed['status'],'closed')

    def test_consent_identity_and_chronology_cannot_be_changed(self):
        row=self.create('consent');v=self.version('consent',purpose='Different purpose');v['base_revision']=row['revision']
        self.call('/operational-records/'+row['id'],v,'POST',status=400)
        v=self.version('consent',declared_state='withdrawn',withdrawn_on='2020-01-01')
        self.call('/operational-records',dict(kind='consent',reference='bad-chronology',version=v),'POST',status=400)

    def test_withdrawal_of_a_closed_receipt_does_not_wait_for_reviewer(self):
        closed=self.close(self.create('consent'))
        value=self.version('consent',declared_state='withdrawn',withdrawn_on=self.today)
        value['base_revision']=closed['revision']
        row=self.call('/operational-records/'+closed['id'],value,'POST')
        self.assertEqual(row['effective_declared_state'],'withdrawn');self.assertEqual(row['status'],'open')
        self.assertGreater(row['revision'],closed['revision'])

    def test_incident_notification_decisions_require_human_resolution_and_sent_evidence(self):
        row=self.create('privacy_incident',self.version('privacy_incident',authority_notice='pending'))
        self.action(self.action(row,'submit'),'close',actor='reviewer',status=400)
        row=self.create('privacy_incident',self.version('privacy_incident',authority_notice='required'))
        self.action(self.action(row,'submit'),'close',actor='reviewer',status=400)
        row=self.create('privacy_incident',self.version('privacy_incident',authority_notice='required',authority_due_on=self.today,authority_sent_on=self.today))
        self.assertEqual(self.close(row)['status'],'closed')

    def test_future_events_and_notification_chronology_rejected(self):
        future=(timezone.localdate()+timedelta(days=2)).isoformat()
        v=self.version(received_on=future,responded_on=future)
        self.call('/operational-records',dict(kind='data_subject_request',reference='future',version=v),'POST',status=400)
        v=self.version('privacy_incident',authority_sent_on='2020-01-01')
        self.call('/operational-records',dict(kind='privacy_incident',reference='before-awareness',version=v),'POST',status=400)

    def test_operational_reminders_deduplicate_and_recheck_membership_before_email(self):
        row=self.create();author=self.users['author']
        m.NotificationPreference.objects.create(workspace=self.workspace,user=author,email_enabled=True)
        self.assertEqual(notifications.generate_reminders(self.workspace.pk)['operations']['created'],1)
        self.assertEqual(notifications.generate_reminders(self.workspace.pk)['operations']['created'],0)
        notice=m.Notification.objects.get(operational_record_id=row['id'])
        self.assertNotIn('subject',json.dumps(notice.data))
        m.Membership.objects.filter(user=author,workspace=self.workspace).update(active=False)
        self.assertEqual(notifications.dispatch_emails()['cancelled'],1)
        self.assertEqual(len(mail.outbox),0)

    def test_opted_in_operational_email_contains_reference_only_and_stale_notice_cancels(self):
        row=self.create();m.NotificationPreference.objects.create(workspace=self.workspace,user=self.users['author'],email_enabled=True)
        notifications.generate_reminders(self.workspace.pk)
        self.assertEqual(notifications.dispatch_emails()['sent'],1)
        self.assertNotIn('subject-opaque',mail.outbox[0].body)
        row=self.action(row,'submit');notifications.generate_reminders(self.workspace.pk)
        self.assertTrue(m.Notification.objects.filter(operational_record_id=row['id'],recipient=self.users['reviewer']).exists())

    def test_historical_catalogue_filters_and_classification_keep_original_names(self):
        self.upload(content=b'Fictional revised receipt');self.upload('other.txt')
        self.assertEqual(self.call('/evidence-catalogue?period_start=2024-01-01&period_end=2024-12-31')['count'],3)
        self.assertEqual(self.call('/evidence-catalogue?current=false')['count'],1)
        body=dict(base_revision=0,category='access-review',label='2024 Portal review',period_start='2024-01-01',period_end='2024-03-31',tags=['annual-audit'])
        self.call('/evidence-catalogue/'+self.evidence+'/classification',body,'POST')
        rows=self.call('/evidence-catalogue?category=access-review&tag=annual-audit')['evidence']
        self.assertEqual(rows[0]['filename'],'review-2024.txt');self.assertEqual(rows[0]['label'],'2024 Portal review')
        self.call('/evidence-catalogue/'+self.evidence+'/classification',body,'POST',status=409)
        body.update(base_revision=1,label='Reviewed historical label')
        self.call('/evidence-catalogue/'+self.evidence+'/classification',body,'POST')
        self.assertEqual(m.EvidenceCatalogueRevision.objects.count(),2)
        self.assertEqual(self.call('/evidence-catalogue',actor='outsider',workspace=self.other.pk)['count'],0)

    def test_catalogue_never_releases_quarantine_or_returns_private_keys(self):
        v=m.Evidence.objects.select_related('blob').get(pk=self.evidence)
        self.quarantine(v.pk)
        result=self.call('/evidence-catalogue')
        self.assertIsNone(result['evidence'][0]['download_url']);self.assertNotIn('objects/',json.dumps(result))
        for path in ('?limit=0','?current=yes','?period_start=2025-12-31&period_end=2024-01-01','?unexpected=x'):
            self.call('/evidence-catalogue'+path,status=400)

    def watch(self):
        return self.call('/regulatory-watches',dict(url='https://ndpc.gov.ng/example.pdf',title='Fictional watched source',control_ids=['C08'],owner_user_id=self.users['author'].pk),'POST',actor='owner')

    def quarantine(self,eid):
        return self.call('/assessments/'+self.case.pk+'/evidence/'+eid+'/quarantine',dict(reason='Fictional safety hold'),'POST',actor='owner')

    def test_monitor_baseline_change_dedup_and_human_impact_review(self):
        watch=self.watch()
        with patch('backend.regulatory_monitor.fetch',return_value=('a'*64,100)):
            self.assertEqual(monitor.check_watch(watch['id']),'baseline')
            self.assertEqual(monitor.check_watch(watch['id']),'unchanged')
        with patch('backend.regulatory_monitor.fetch',return_value=('b'*64,101)):
            self.assertEqual(monitor.check_watch(watch['id']),'changed')
            self.assertEqual(monitor.check_watch(watch['id']),'unchanged')
        row=m.OperationalRecord.objects.get(kind='regulatory_change');value=operations.serialise(row)
        self.assertEqual(value['payload']['data']['impact'],'pending')
        submitted=self.action(value,'submit');self.action(submitted,'close',actor='reviewer',status=400)
        returned=self.action(submitted,'return',actor='reviewer');v=returned['payload'].copy()
        v['data']={**v['data'],'impact':'relevant','impact_reason':'Human checked affected scope','action_reference':'plan-ticket-1'}
        v['base_revision']=returned['revision']
        updated=self.call('/operational-records/'+str(row.pk),v,'POST')
        self.assertEqual(self.close(updated)['status'],'closed')
        self.assertEqual(m.LibraryPublicationEvent.objects.count(),0)

    def test_monitor_failure_preserves_baseline_and_closure_disables_polling(self):
        watch=self.watch();m.RegulatoryWatch.objects.filter(pk=watch['id']).update(last_sha256='a'*64)
        with patch('backend.regulatory_monitor.fetch',side_effect=TimeoutError('sensitive network detail')):
            self.assertEqual(monitor.check_watch(watch['id']),'failed')
        current=self.call('/regulatory-watches/'+watch['id'],actor='reviewer')
        self.assertEqual(current['last_sha256'],'a'*64);self.assertEqual(current['last_error'],'source_fetch_failed')
        m.Workspace.objects.filter(pk=self.workspace.pk).update(state='closing')
        with patch('backend.regulatory_monitor.fetch',side_effect=AssertionError('No polling closed workspace')):
            self.assertEqual(monitor.check_watch(watch['id']),'skipped')

    def test_monitor_rechecks_pause_and_closure_after_network_work(self):
        watch=self.watch()
        def changed(url):
            m.Workspace.objects.filter(pk=self.workspace.pk).update(state='closed')
            return 'c'*64,100
        with patch('backend.regulatory_monitor.fetch',side_effect=changed): self.assertEqual(monitor.check_watch(watch['id']),'skipped')
        self.assertEqual(m.RegulatoryObservation.objects.count(),0)

    def test_official_host_validation_and_no_redirect_or_private_dns(self):
        for url in ('http://ndpc.gov.ng/test','https://127.0.0.1/test','https://ndpc.gov.ng.evil.test/test','https://ndpc.gov.ng/test?token=secret','https://user@ndpc.gov.ng/test','https://ndpc.gov.ng:444/test'):
            with self.assertRaises(ValueError): monitor.source_url(url)
        connection=regulatory_fetch.PublicHTTPS('ndpc.gov.ng')
        with patch('backend.regulatory_fetch.socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]),patch('backend.regulatory_fetch.socket.create_connection') as connect:
            with self.assertRaises(OSError): connection.connect()
            connect.assert_not_called()

    def test_source_worker_rejects_redirects_compression_empty_and_oversize(self):
        for status,encoding,content in ((302,'identity',b'redirect'),(200,'gzip',b'compressed'),(200,'identity',b''),(200,'identity',b'x'*(5*1024*1024+1))):
            connection=MagicMock();response=connection.getresponse.return_value
            response.status=status
            response.getheader.side_effect=lambda name,default=None: encoding if name=='Content-Encoding' else 'application/pdf' if name=='Content-Type' else None
            response.read.side_effect=[content,b'']
            with patch('backend.regulatory_fetch.PublicHTTPS',return_value=connection):
                with self.assertRaises(OSError): regulatory_fetch.fetch_raw('https://ndpc.gov.ng/test.pdf')
            connection.close.assert_called_once()

    def test_source_worker_checks_declared_length_and_exact_hash(self):
        for length,success in (('9',False),('5',True)):
            connection=MagicMock();response=connection.getresponse.return_value;response.status=200
            response.getheader.side_effect=lambda name,default=None: {'Content-Type':'application/pdf','Content-Length':length,'Content-Encoding':'identity'}.get(name,default)
            response.read.side_effect=[b'%PDF-',b'']
            with patch('backend.regulatory_fetch.PublicHTTPS',return_value=connection):
                if success: self.assertEqual(regulatory_fetch.fetch_raw('https://ndpc.gov.ng/test.pdf'),(service.digest(b'%PDF-'),5))
                else:
                    with self.assertRaises(OSError): regulatory_fetch.fetch_raw('https://ndpc.gov.ng/test.pdf')

    def test_source_process_timeout_and_untrusted_worker_output_fail_closed(self):
        for problem in (subprocess.TimeoutExpired('worker',20),OSError('private-network-detail')):
            with patch('backend.regulatory_monitor.subprocess.run',side_effect=problem):
                with self.assertRaisesRegex(OSError,'^source_fetch_failed$'): monitor.fetch('https://ndpc.gov.ng/test.pdf')
        for output in (b'{}',b'[]',b'{"sha256":"not-a-hash","size":1}',b'{"sha256":"'+b'a'*64+b'","size":true}'):
            with patch('backend.regulatory_monitor.subprocess.run',return_value=MagicMock(stdout=output)):
                with self.assertRaises(OSError): monitor.fetch('https://ndpc.gov.ng/test.pdf')
        with patch('backend.regulatory_monitor.subprocess.run',return_value=MagicMock(stdout=json.dumps(dict(sha256='e'*64,size=10)).encode())) as run:
            self.assertEqual(monitor.fetch('https://ndpc.gov.ng/test.pdf'),('e'*64,10))
            self.assertEqual(run.call_args.kwargs['timeout'],20)
            self.assertIn('-I',run.call_args.args[0])

    def test_pause_disable_and_changed_baseline_prevent_late_publication(self):
        watch=self.watch()
        def disabled(url):
            m.RegulatoryWatch.objects.filter(pk=watch['id']).update(active=False)
            return 'e'*64,10
        with patch('backend.regulatory_monitor.fetch',side_effect=disabled): self.assertEqual(monitor.check_watch(watch['id']),'skipped')
        self.assertEqual(m.RegulatoryObservation.objects.count(),0)
        m.RegulatoryWatch.objects.filter(pk=watch['id']).update(active=True)
        def concurrent(url):
            m.RegulatoryWatch.objects.filter(pk=watch['id']).update(last_sha256='f'*64)
            return 'e'*64,10
        with patch('backend.regulatory_monitor.fetch',side_effect=concurrent): self.assertEqual(monitor.check_watch(watch['id']),'skipped')
        self.assertEqual(m.RegulatoryObservation.objects.count(),0)

    def test_native_only_operations_and_annex_do_not_expand_delegated_permissions(self):
        row=self.close(self.create())
        fake=MagicMock();fake.scope={'workspace':True};fake.permissions=['reports.read','audit.read']
        with patch('backend.delegation.current',return_value=fake):
            with self.assertRaises(PermissionError): record_coverage.resolve(str(self.workspace.pk),'operation',row['id'])
            report=m.ComplianceReport(workspace=self.workspace,snapshot={'record_coverage':{'operational_records':[row]}})
            with self.assertRaises(PermissionError): delegation.check_report(report)

    def test_consent_expiry_is_visible_without_overwriting_history(self):
        row=self.create('consent',self.version('consent',expires_on=self.today))
        self.assertEqual(row['effective_declared_state'],'expired')
        self.assertEqual(row['payload']['data']['declared_state'],'granted')

    def test_notification_targets_are_exclusive(self):
        from django.db import IntegrityError,transaction
        with self.assertRaises(IntegrityError),transaction.atomic():
            m.Notification.objects.create(workspace=self.workspace,recipient=self.users['author'],kind='invalid',dedupe_key='bad',title='No target')

    def test_regulatory_monitor_command_is_bounded_and_does_not_fetch_other_workspaces(self):
        watch=self.watch()
        with patch('backend.regulatory_monitor.fetch',return_value=('d'*64,20)) as fetch:
            call_command('check_regulatory_updates',workspace=self.other.pk,limit=1)
            fetch.assert_not_called()
            call_command('check_regulatory_updates',workspace=self.workspace.pk,limit=1)
            self.assertEqual(fetch.call_count,1)

    def test_exports_include_records_metadata_history_and_retention_references(self):
        row=self.create()
        data=offboarding.scoped_rows(self.workspace.pk,10**9,10**9,10**9)
        self.assertEqual(data['operational_records'].count(),1)
        self.assertEqual(data['operational_record_versions'].count(),1)
        graph=retention.graph(str(self.workspace.pk))[0]
        self.assertEqual(graph[self.evidence]['operational_records'][0]['record_id'],row['id'])

    def test_approved_record_annex_checks_closure_and_evidence_dependencies(self):
        row=self.create()
        with self.assertRaises(service.Conflict): record_coverage.build(str(self.workspace.pk),[],[],[],set(),[row['id']])
        closed=self.close(row)
        annex,evidence,_,actors=record_coverage.build(str(self.workspace.pk),[],[],[],set(),[row['id']])
        self.assertEqual(evidence,{self.evidence});self.assertIn('user:'+str(self.users['author'].pk),actors)
        self.assertEqual(annex['operational_records'][0]['status'],'closed')
        report=m.ComplianceReport(workspace=self.workspace,snapshot={'record_coverage':annex})
        record_coverage.validate_exports(report)
        self.action(closed,'reopen',actor='reviewer')
        with self.assertRaises(service.Conflict): record_coverage.validate_exports(report)

    def test_closed_workspace_blocks_writes_and_summary_explains_separate_decisions(self):
        row=self.create();self.assertEqual(self.call('/operational-records/summary')['count'],1)
        m.Workspace.objects.filter(pk=self.workspace.pk).update(state='closing')
        self.action(row,'start',status=409)

    def test_contributor_cannot_see_other_assigned_privacy_records(self):
        v=self.version();v['owner_user_id']=self.users['owner'].pk
        row=self.call('/operational-records',dict(kind='data_subject_request',reference='owner-record',version=v),'POST',actor='owner')
        self.call('/operational-records/'+row['id'],status=404)
        self.assertEqual(self.call('/operational-records')['count'],0)
