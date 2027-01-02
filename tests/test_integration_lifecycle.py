"""Lifecycle regressions use disposable Django records and mocked AWS only."""
import os
import unittest
from uuid import uuid4
from unittest.mock import Mock,patch
from django.utils import timezone
from backend import aws_provider,integrations,jobs,models as m
from .test_company_workflow_live import CompanyWorkflowLiveTests

class IntegrationLifecycleTests(CompanyWorkflowLiveTests):
    def endpoint(self,row,action):return self.base+'/'+row['id']+'/'+action
    def transition(self,row,action,**kwargs):return self.call(self.endpoint(row,action),{'base_revision':row['revision']},**kwargs)
    def fixture_job(self,row,state):
        job=m.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.user,execution_user=self.user,kind='provider_collection',fingerprint=uuid4().hex,payload={},status=state)
        run=m.ProviderCollectionRun.objects.create(connection_id=row['id'],connection_revision=row['revision'],job=job)
        return job,run

    def test_archive_and_restore_keep_identity_and_never_authorize(self):
        row=self.call(self.base,{'provider':'aws','label':'Unfinished fixture'})
        with patch('backend.aws_provider.session') as cloud:
            archived=self.transition(row,'archive')['connection']
            self.assertEqual(archived['status'],'archived')
            self.call(self.endpoint(archived,'authorize'),status=409)
            self.call(self.endpoint(archived,'runs'),status=409)
            self.call(self.endpoint(archived,'deployment'),method='GET',status=409)
            restored=self.transition(archived,'reconnect')['connection']
            cloud.assert_not_called()
        self.assertEqual(restored['id'],row['id']);self.assertEqual(restored['external_id'],row['external_id'])
        self.assertEqual(restored['status'],'draft');self.assertFalse(restored['schedule_enabled'])
        self.assertEqual(m.ProviderConnection.objects.count(),1)
        self.assertTrue(m.AccessEvent.objects.filter(operation='connection_archived').exists())
        self.assertTrue(m.AccessEvent.objects.filter(operation='connection_restored').exists())

    def test_connected_requires_disconnect_before_archive(self):
        row=self.connected();self.transition(row,'archive',status=409)
        self.assertEqual(m.ProviderConnection.objects.get(pk=row['id']).status,'connected')

    def test_disconnect_cancels_all_active_states_but_not_other_connections(self):
        row=self.connected();other=self.connected()
        active=[self.fixture_job(row,state) for state in ['queued','running','retry_wait']]
        unaffected,_=self.fixture_job(other,'queued')
        response=self.transition(row,'disconnect')
        self.assertEqual(response['cancelled_jobs'],3)
        for job,run in active:
            job.refresh_from_db();run.refresh_from_db()
            self.assertEqual(job.status,'cancelled');self.assertFalse(job.retryable)
            self.assertIsNone(job.lease_token);self.assertIsNone(job.lease_until);self.assertIsNotNone(job.finished_at)
            self.assertEqual(run.status,'cancelled')
            self.call('/v1/jobs/'+str(job.pk)+'/retry',{},status=409)
        unaffected.refresh_from_db();self.assertEqual(unaffected.status,'queued')
        self.assertTrue(response['history_preserved']);self.assertIn('AWS',response['customer_action'])

    def test_inflight_result_cannot_publish_after_reconnect(self):
        row=self.connected();self.call(self.endpoint(row,'runs'),status=202)
        job=jobs.claim('lifecycle-fixture');token=job.lease_token
        stopped=self.transition(row,'disconnect')['connection']
        self.assertTrue(job.attempt_history.exists())
        restored=self.transition(stopped,'reconnect')['connection']
        with patch('backend.aws_provider.session',return_value=(Mock(),{'account_id':'123456789012'})):
            self.call(self.endpoint(restored,'authorize'))
        self.assertFalse(jobs.complete(job.pk,token,self.snapshot()))
        job.refresh_from_db();self.assertEqual(job.status,'cancelled')
        self.assertEqual(job.attempt_history.get().outcome,'cancelled')
        self.assertFalse(m.Evidence.objects.exists())

    def test_published_history_evidence_and_audit_survive_disconnect_archive_restore(self):
        row=self.connected();queued=self.call(self.endpoint(row,'runs'),status=202)
        with patch('backend.aws_provider.collect',return_value=self.snapshot()):self.assertEqual(jobs.perform_one('retained-fixture'),'succeeded')
        run=m.ProviderCollectionRun.objects.get(pk=queued['id']);eid=run.evidence_id;findings=run.findings;events=m.AccessEvent.objects.count()
        stopped=self.transition(row,'disconnect')['connection']
        archived=self.transition(stopped,'archive')['connection']
        restored=self.transition(archived,'reconnect')['connection']
        self.assertEqual(restored['external_id'],row['external_id'])
        run.refresh_from_db();self.assertEqual(run.status,'collected');self.assertEqual(run.evidence_id,eid);self.assertEqual(run.findings,findings)
        self.assertTrue(m.Evidence.objects.filter(pk=eid).exists());self.assertGreater(m.AccessEvent.objects.count(),events)
        self.assertEqual(len(self.call(self.endpoint(restored,'runs'),method='GET')['runs']),1)
        self.assertEqual(jobs.perform_one('retained-evidence-fixture'),'succeeded')
        run.evidence.refresh_from_db();self.assertIn(run.evidence.status,integrations.service.PROCESSED)

    def test_reconnect_never_restores_schedule_or_collects(self):
        row=self.connected();row=self.call(self.base+'/'+row['id'],{'base_revision':row['revision'],'cadence':'daily','schedule_enabled':True},'PATCH')
        stopped=self.transition(row,'disconnect')['connection'];restored=self.transition(stopped,'reconnect')['connection']
        self.assertEqual(restored['status'],'draft');self.assertFalse(restored['schedule_enabled']);self.assertIsNone(restored['next_run_at'])
        self.call(self.endpoint(restored,'runs'),status=409)
        self.assertEqual(integrations.schedule_due(),0)
        self.assertFalse(m.ProviderCollectionRun.objects.exists())

    def test_authorization_failure_is_actionable_persisted_and_stops_jobs(self):
        row=self.connected();job,_=self.fixture_job(row,'queued')
        with patch('backend.aws_provider.session',side_effect=aws_provider.CollectionError('aws_access_denied')):
            response=self.call(self.endpoint(row,'authorize'),status=400)
        self.assertIn('External ID',response['error']);self.assertEqual(response['code'],'aws_access_denied')
        current=self.call(self.base+'/'+row['id'],method='GET')
        self.assertEqual(current['status'],'reauthorization_required');self.assertFalse(current['schedule_enabled'])
        self.assertEqual(current['authorization_issue']['code'],'aws_access_denied');self.assertTrue(current['authorization_issue']['next_steps'])
        self.assertEqual(current['external_id'],row['external_id']);job.refresh_from_db();self.assertEqual(job.status,'cancelled')
        self.call(self.endpoint(current,'runs'),status=409)

    def test_tenant_viewer_and_revision_guards_protect_all_transitions(self):
        row=self.call(self.base,{'provider':'aws'})
        foreign=m.Workspace.objects.create(name='Foreign fixture',created_by=self.user);m.Membership.objects.create(workspace=foreign,user=self.user,role='owner')
        for action in ['disconnect','archive','reconnect']:
            self.transition(row,action,wid=foreign.pk,status=404)
            self.call(self.endpoint(row,action),{'base_revision':999},status=409)
            self.call(self.endpoint(row,action),{'base_revision':row['revision'],'external_id':'overwrite-attempt'},status=400)
        m.Membership.objects.filter(workspace=self.workspace,user=self.user).update(role='viewer')
        for action in ['disconnect','archive','reconnect']:self.transition(row,action,status=403)
        saved=m.ProviderConnection.objects.get(pk=row['id']);self.assertEqual(saved.external_id,row['external_id']);self.assertEqual(saved.status,'draft')

    def test_scope_changes_invalidate_authorization_and_cancel_old_job(self):
        row=self.connected();job,_=self.fixture_job(row,'queued')
        updated=self.call(self.base+'/'+row['id'],{'base_revision':row['revision'],'config':dict(row['config'],resources=['IAM','S3'])},'PATCH')
        self.assertEqual(updated['status'],'draft');self.assertFalse(updated['schedule_enabled']);self.assertEqual(updated['external_id'],row['external_id'])
        job.refresh_from_db();self.assertEqual(job.status,'cancelled')

    def test_expired_aws_login_has_credential_specific_error(self):
        from botocore.exceptions import ClientError
        base=Mock();base.client.return_value.get_caller_identity.side_effect=ClientError({'Error':{'Code':'ExpiredToken'}},'GetCallerIdentity')
        from types import SimpleNamespace
        row=SimpleNamespace(config={'role_arn':'arn:aws:iam::123456789012:role/Evidence'})
        with patch.dict(os.environ,COMPLIAID_AWS_PRINCIPAL_ARN='arn:aws:iam::999999999999:role/Collector'),patch('backend.aws_provider.boto3.Session',return_value=base):
            with self.assertRaises(aws_provider.CollectionError) as caught:aws_provider.session(row)
        self.assertEqual(caught.exception.code,'aws_collector_credentials_expired')

    def test_worker_authorization_failure_pauses_schedule_and_requires_review(self):
        row=self.connected();row=self.call(self.base+'/'+row['id'],{'base_revision':row['revision'],'cadence':'daily','schedule_enabled':True},'PATCH')
        self.call(self.endpoint(row,'runs'),status=202)
        with patch('backend.aws_provider.collect',side_effect=aws_provider.CollectionError('aws_collector_credentials_expired')):
            self.assertEqual(jobs.perform_one('expired-credentials-fixture'),'failed')
        updated=self.call(self.base+'/'+row['id'],method='GET')
        self.assertEqual(updated['status'],'reauthorization_required');self.assertFalse(updated['schedule_enabled'])
        self.assertEqual(updated['external_id'],row['external_id'])
        self.assertEqual(updated['authorization_issue']['code'],'aws_collector_credentials_expired')
        notice=m.Notification.objects.get(kind='provider_collection')
        self.assertIsNotNone(notice.provider_run_id);self.assertEqual(notice.workspace_id,self.workspace.pk)
        from backend.notifications import deliverable
        self.assertFalse(deliverable(notice));self.assertFalse(m.NotificationEmail.objects.exists())

    def test_per_request_authority_check_fails_after_disconnect(self):
        row=self.connected();self.call(self.endpoint(row,'runs'),status=202);job=jobs.claim('checkpoint-fixture')
        with patch('backend.aws_provider.collect',return_value=self.snapshot()) as collector:integrations.prepare(job)
        check=collector.call_args.kwargs['check_authority'];check()
        self.transition(row,'disconnect')
        with self.assertRaises(PermissionError):check()

    def test_real_sdk_event_blocks_subsequent_request_without_network(self):
        import boto3
        from botocore.stub import Stubber
        from types import SimpleNamespace
        from datetime import datetime,timezone as dt_timezone
        client=boto3.client('iam',region_name='us-east-1',aws_access_key_id='fictional',aws_secret_access_key='fictional')
        stub=Stubber(client)
        stub.add_response('list_users',{'Users':[{'Path':'/','UserName':'fixture','UserId':'AIDAFICTIONAL123456789','Arn':'arn:aws:iam::123456789012:user/fixture','CreateDate':datetime(2026,1,1,tzinfo=dt_timezone.utc)}]}, {'MaxItems':50})
        stub.add_response('list_mfa_devices',{'MFADevices':[]},{'UserName':'fixture','MaxItems':100})
        seen=[]
        def check():
            seen.append(True)
            if len(seen)==3:raise PermissionError('Disconnected before next request')
        connection=SimpleNamespace(config={'regions':['eu-north-1'],'resources':['IAM']})
        with stub,patch('backend.aws_provider.session',return_value=(SimpleNamespace(client=lambda *a,**kw:client),{'account_id':'123456789012'})):
            with self.assertRaises(PermissionError):aws_provider.collect(connection,check_authority=check)
        self.assertEqual(len(seen),3)

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(IntegrationLifecycleTests(name) for name in IntegrationLifecycleTests.__dict__ if name.startswith('test_'))
