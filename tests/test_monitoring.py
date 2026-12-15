from .security_support import login as security_login
"""Operator API permissions, real incident fences, readiness, heartbeats and alert episodes."""
from datetime import timedelta
import io
import json
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.http import JsonResponse
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from backend import incident_controls, jobs, models, monitoring, notifications, private_storage, recovery_journal, service
from backend.operational_middleware import RequestLogMiddleware
from .private_support import PrivateStorageTestMixin


@override_settings(LOCAL_DEV=False,PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],MONITOR_MIN_FREE_BYTES=0)
class MonitoringTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp()
        self.owner,self.client = self.account("owner")
        self.operator,self.operator_client = self.account("operator",operator=True)
        self.workspace = models.Workspace.objects.create(name="Fictional monitored workspace",created_by=self.owner)
        self.foreign = models.Workspace.objects.create(name="Another workspace",created_by=self.owner)
        for workspace in (self.workspace,self.foreign): models.Membership.objects.create(workspace=workspace,user=self.owner,role="owner")
        self.case = models.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity="Fictional Bank",
            application="Settlement",environment="test",start="2026-04-01",end="2026-06-30",control="C08")
        self.blob = private_storage.store(self.workspace.pk,b"Fictional evidence","fixture")
        self.evidence = models.Evidence.objects.create(id=uuid4().hex,case=self.case,filename="fixture.txt",seq=1,
            digest=self.blob.sha256,original=b"",blob=self.blob,status="queued",actor="fixture")
        recovery_journal.initialise()

    def account(self,name,operator=False):
        user=get_user_model().objects.create_user(username=name+"@example.com",email=name+"@example.com",password="Fixture password 87!",
            is_superuser=operator,is_staff=operator)
        models.AccountProfile.objects.create(user=user,email_verified=True)
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost"); security_login(client,user)
        return user,client

    def call(self,path,body=None,method="GET",status=200,client=None,workspace=None):
        client=client or self.operator_client
        headers={"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,path,data=json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1200])
        return response.json()

    def switch(self,name="jobs",paused=True,scope="global",revision=0,status=200):
        return self.call(f"/v1/operations/controls/{name}?scope={scope}",dict(base_revision=revision,paused=paused,reason="Fictional incident response"),"PUT",status=status)

    def job(self,kind="assessment",workspace=None):
        workspace=workspace or self.workspace
        payload=dict(case_id=self.case.pk,evidence_id=self.evidence.pk,digest=self.evidence.digest) if kind in ("extract_evidence","scan_evidence") else {}
        return models.BackgroundJob.objects.create(workspace=workspace,requested_by=self.owner,execution_user=self.owner,
            kind=kind,fingerprint=uuid4().hex,payload=payload)

    def test_operator_permission_verified_email_and_csrf(self):
        for path in ("status","workers","alerts","controls/jobs"):
            self.call("/v1/operations/"+path,status=403,client=self.client)
        self.assertEqual(Client(HTTP_HOST="localhost").get("/v1/operations/status").status_code,401)
        response=self.operator_client.put("/v1/operations/controls/jobs",data="{}",content_type="application/json")
        self.assertEqual(response.status_code,403)
        models.AccountProfile.objects.filter(user=self.operator).update(email_verified=False)
        self.call("/v1/operations/status",status=403)

    def test_public_liveness_readiness_minimal_and_no_authentication_required(self):
        client=Client(HTTP_HOST="localhost")
        self.assertEqual(client.get("/health/live").json(),dict(status="alive"))
        response=client.get("/health/ready")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json(),dict(status="ready"))
        self.assertIn("X-Request-ID",response)
        self.assertEqual(response["Cache-Control"],"private, no-store")
        self.assertEqual(client.post("/health/live").status_code,405)

    def test_readiness_degrades_when_scanner_storage_or_journal_fails(self):
        for probe in ("probe_scanner","probe_storage","probe_journal","probe_database"):
            with patch("backend.monitoring."+probe,return_value=dict(ok=False,code="probe_unavailable")):
                response=Client(HTTP_HOST="localhost").get("/health/ready")
                self.assertEqual((response.status_code,response.json()),(503,dict(status="degraded")))
        self.assertFalse(models.RequestFailure.objects.exists())

    @override_settings(CLAMSCAN_HEALTH_CACHE_SECONDS=0)
    def test_scanner_health_uses_adapter_and_timeout_without_customer_data(self):
        from backend.scanning import ClamAVScanner
        with patch("backend.scanning.subprocess.run") as process:
            process.return_value.returncode=0
            self.assertTrue(ClamAVScanner().health())
            self.assertIn("probe.txt",process.call_args.args[0][-1])
            self.assertEqual(process.call_args.kwargs["timeout"],settings.CLAMSCAN_HEALTH_TIMEOUT)
        with patch("backend.scanning.subprocess.run",side_effect=OSError("SECRET PATH")):
            with override_settings(DOCUMENT_SCANNER="backend.scanning.ClamAVScanner"):
                self.assertFalse(monitoring.probe_scanner()["ok"])

    def test_pause_revision_history_and_recovery_journal(self):
        before=self.call("/v1/operations/controls/jobs")
        self.assertEqual((before["revision"],before["paused"]),(0,False))
        result=self.switch()
        self.assertEqual((result["revision"],result["paused"]),(1,True))
        self.assertEqual(result["history"][0]["actor"],"user:"+str(self.operator.pk))
        self.assertIsNotNone(result["history"][0]["request_id"])
        self.switch(paused=False,revision=0,status=409)
        self.switch(paused=False,revision=1)
        self.assertEqual(models.OperationalControlEvent.objects.count(),2)
        head,events=recovery_journal.read()
        self.assertEqual(events[-1]["kind"],"operation_control")
        self.assertFalse(events[-1]["payload"]["paused"])

    def test_global_and_workspace_pauses_combine_without_cross_workspace_effects(self):
        self.switch("uploads",scope=str(self.workspace.pk))
        self.assertTrue(incident_controls.paused("uploads",self.workspace.pk))
        self.assertFalse(incident_controls.paused("uploads",self.foreign.pk))
        self.switch("uploads")
        result=self.switch("uploads",paused=False,scope=str(self.workspace.pk),revision=1)
        self.assertFalse(result["paused"]); self.assertTrue(result["effective_paused"])
        self.assertTrue(incident_controls.paused("uploads",self.foreign.pk))

    def test_control_validation_and_unknown_workspace(self):
        self.call("/v1/operations/controls/unknown",status=404)
        self.switch(scope=str(uuid4()),status=404)
        self.call("/v1/operations/controls/jobs?scope=bad",status=400)
        self.call("/v1/operations/controls/jobs",dict(base_revision=0,paused="yes",reason="Invalid"),"PUT",status=400)

    def test_upload_pause_blocks_sync_and_async_api_and_legacy_form(self):
        self.switch("uploads")
        for path in (f"/v1/assessments/{self.case.pk}/evidence?filename=fixture.txt",f"/v1/assessments/{self.case.pk}/evidence/jobs?filename=fixture.txt","/"):
            self.call(path,{},"POST",status=409,client=self.client)
        self.call(f"/v1/assessments/{self.case.pk}",client=self.client)

    def test_assessment_pause_blocks_runs_evaluation_and_retest(self):
        self.switch("assessments")
        for path in (f"/v1/assessments/{self.case.pk}/runs",f"/v1/assessments/{self.case.pk}/evaluate",f"/v1/assessments/{self.case.pk}/runs/jobs",
            f"/v1/tasks/{uuid4()}/submissions/{uuid4()}/retest"):
            self.call(path,{},"POST",status=409,client=self.client)

    def test_paused_queue_is_preserved_and_claim_can_find_other_workspace(self):
        paused=self.job(); available=self.job(workspace=self.foreign)
        self.switch(scope=str(self.workspace.pk))
        self.assertEqual(jobs.claim("fixture").pk,available.pk)
        paused.refresh_from_db(); self.assertEqual((paused.status,paused.attempts),("queued",0))
        self.assertIsNone(jobs.claim("fixture",self.workspace.pk))
        self.switch(paused=False,scope=str(self.workspace.pk),revision=1)
        self.assertEqual(jobs.claim("fixture",self.workspace.pk).pk,paused.pk)

    def test_service_pause_only_filters_matching_job_kinds(self):
        extraction=self.job("extract_evidence"); assessment=self.job()
        self.switch("uploads")
        self.assertEqual(jobs.claim("fixture").pk,assessment.pk)
        extraction.refresh_from_db(); self.assertEqual(extraction.status,"queued")

    def test_pause_fences_running_worker_and_late_publication_even_after_resume(self):
        job=self.job("extract_evidence")
        claimed=jobs.claim("fixture")
        self.blob.state="scanning"; self.blob.scan_token=uuid4(); self.blob.save()
        result=self.switch("jobs")
        self.assertEqual(result["history"][0]["effects"]["running_jobs_fenced"],1)
        self.switch(paused=False,revision=1)
        self.assertFalse(jobs.complete(job.pk,claimed.lease_token,("extracted",[("line:1","late")])) )
        self.blob.refresh_from_db(); job.refresh_from_db()
        self.assertEqual((job.status,job.retryable),("cancelled",True))
        self.assertEqual(self.blob.state,"quarantined"); self.assertIsNone(self.blob.scan_token)
        self.assertFalse(models.Exhibit.objects.exists())

    def test_journal_failure_rolls_back_pause_and_worker_fencing(self):
        job=self.job(); claimed=jobs.claim("fixture")
        with patch("backend.recovery_journal.append_raw",side_effect=OSError("secret")):
            self.switch(status=409)
        job.refresh_from_db()
        self.assertFalse(incident_controls.paused("jobs"))
        self.assertEqual(job.lease_token,claimed.lease_token)
        self.assertEqual(job.status,"running")

    def test_reading_queued_job_and_cancelling_remains_available_while_paused(self):
        job=self.job()
        self.switch()
        self.call(f"/v1/jobs/{job.pk}",client=self.client)
        self.call(f"/v1/jobs/{job.pk}/cancel",{},"POST",client=self.client)
        self.call(f"/v1/jobs/{job.pk}/retry",{},"POST",status=409,client=self.client)

    def test_worker_heartbeat_fresh_stale_and_stopped(self):
        monitoring.worker_start("fixture-watch",mode="watch")
        self.assertTrue(monitoring.workers()[0]["fresh"])
        models.WorkerHeartbeat.objects.filter(pk="fixture-watch").update(last_seen=timezone.now()-timedelta(minutes=10))
        self.assertFalse(monitoring.workers()[0]["fresh"])
        monitoring.worker_tick("fixture-watch",stopped=True)
        self.assertEqual(monitoring.workers()[0]["state"],"stopped")
        self.assertFalse(monitoring.workers()[0]["fresh"])

    def test_busy_worker_is_current_only_while_its_job_lease_is_valid(self):
        self.job(); claimed=jobs.claim("fixture")
        monitoring.worker_start("fixture-watch",mode="watch")
        monitoring.worker_tick("fixture-watch",job=claimed)
        models.WorkerHeartbeat.objects.filter(pk="fixture-watch").update(last_seen=timezone.now()-timedelta(minutes=10))
        self.assertTrue(monitoring.workers()[0]["fresh"])
        models.BackgroundJob.objects.filter(pk=claimed.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertFalse(monitoring.workers()[0]["fresh"])

    def test_worker_command_records_clean_stop_without_processing_customer_jobs(self):
        output=io.StringIO(); call_command("process_jobs",once=True,stdout=output)
        identity=json.loads(output.getvalue())["worker_id"]
        self.assertEqual(models.WorkerHeartbeat.objects.get(pk=identity).state,"stopped")

    def test_uncovered_queue_alert_respects_worker_scope_and_pause(self):
        self.job(workspace=self.foreign)
        monitoring.worker_start("fixture",self.workspace.pk,"watch")
        data=monitoring.snapshot()
        self.assertEqual(data["queue"]["workspaces_without_watch_worker"],[str(self.foreign.pk)])
        self.switch(scope=str(self.foreign.pk))
        self.assertEqual(monitoring.snapshot()["queue"]["workspaces_without_watch_worker"],[])

    def test_alert_acknowledgement_resolution_and_reopening_episode(self):
        with patch("backend.monitoring.probe_scanner",return_value=dict(ok=False,code="scanner_unavailable")):
            monitoring.refresh_alerts(); monitoring.refresh_alerts()
        alert=models.OperationalAlert.objects.get(code="scanner_unavailable")
        self.assertEqual(alert.history.count(),1)
        self.call(f"/v1/operations/alerts/{alert.pk}",dict(episode=1,reason="Investigating scanner outage"),"POST")
        self.assertEqual(models.OperationalAlert.objects.get(pk=alert.pk).status,"acknowledged")
        monitoring.refresh_alerts()
        alert.refresh_from_db(); self.assertEqual(alert.status,"resolved")
        with patch("backend.monitoring.probe_scanner",return_value=dict(ok=False,code="scanner_unavailable")):
            monitoring.refresh_alerts()
        alert.refresh_from_db(); self.assertEqual((alert.status,alert.episode),("open",2))
        self.call(f"/v1/operations/alerts/{alert.pk}",dict(episode=1,reason="Stale acknowledgement"),"POST",status=409)
        self.assertEqual(alert.history.count(),4)

    def test_overdue_backups_failed_checks_lease_and_queue_alert_conditions(self):
        job=self.job()
        models.BackgroundJob.objects.filter(pk=job.pk).update(created_at=timezone.now()-timedelta(hours=1))
        codes={v["code"] for v in monitoring.conditions(monitoring.snapshot())}
        self.assertTrue({"backup_overdue","recovery_check_overdue","queue_stalled","worker_coverage_missing"}<=codes)
        jobs.claim("fixture")
        models.BackgroundJob.objects.filter(pk=job.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertIn("expired_worker_leases",{v["code"] for v in monitoring.conditions(monitoring.snapshot())})

    def test_database_outage_is_reported_without_claiming_alerts_were_persisted(self):
        with patch("backend.monitoring.probe_database",return_value=dict(ok=False,code="database_unavailable")):
            result=monitoring.refresh_alerts()
        self.assertFalse(result["persisted"])
        self.assertEqual(result["snapshot"]["status"],"degraded")

    def test_request_ids_and_logs_do_not_contain_secrets_or_raw_paths(self):
        identity=str(uuid4())
        with self.assertLogs("compliance.operations",level="INFO") as captured:
            response=self.client.get("/v1/auth/me?password=SECRET_QUERY",HTTP_X_REQUEST_ID=identity,HTTP_AUTHORIZATION="SECRET_AUTH")
        self.assertEqual(response["X-Request-ID"],identity)
        output=" ".join(captured.output)
        self.assertNotIn("SECRET_QUERY",output); self.assertNotIn("SECRET_AUTH",output)
        record=json.loads(captured.records[-1].getMessage())
        self.assertEqual(record["request_id"],identity)
        self.assertEqual(record["route"],"v1/auth/me")
        invalid=self.client.get("/v1/auth/me",HTTP_X_REQUEST_ID="secret-email@example.com")
        self.assertNotEqual(invalid["X-Request-ID"],"secret-email@example.com")

    def test_application_5xx_is_recorded_and_alerted_with_safe_fields(self):
        request=RequestFactory().get("/sensitive/secret@example.com?token=SECRET")
        wrapped=RequestLogMiddleware(lambda request:JsonResponse(dict(error="failed"),status=500))
        with self.assertLogs("compliance.operations",level="ERROR"):
            for _ in range(5): wrapped(request)
        self.assertEqual(models.RequestFailure.objects.count(),5)
        self.assertEqual(models.RequestFailure.objects.first().route,"unmatched")
        self.assertIn("request_error_spike",{c["code"] for c in monitoring.conditions(monitoring.snapshot())})

    def test_monitor_command_reconciles_alerts_without_sending_external_messages(self):
        output=io.StringIO()
        with patch("backend.notifications.send_mail") as sender:
            call_command("monitor_operations",stdout=output)
            sender.assert_not_called()
        self.assertTrue(json.loads(output.getvalue())["persisted"])

    def test_email_pause_preserves_delivery_attempts_and_resume_allows_dispatch(self):
        run=models.Run.objects.create(id=uuid4().hex,case=self.case,fingerprint="fixture",snapshot="{}",actor="fixture")
        task=models.RemediationTask.objects.create(source_run=run,gap_key="fixture",gap_snapshot={},owner=self.owner,
            due_date=timezone.localdate(),created_by="fixture")
        notice=models.Notification.objects.create(workspace=self.workspace,recipient=self.owner,task=task,kind="task_assigned",
            dedupe_key="fixture",title="Fictional notice",data=dict(due_date=task.due_date.isoformat(),task_url="/v1/tasks/fixture"))
        delivery=models.NotificationEmail.objects.create(notification=notice)
        self.switch("email")
        with patch("backend.notifications.send_mail",return_value=1) as sender,patch("backend.notifications.deliverable",return_value=True):
            self.assertEqual(notifications.dispatch_emails()["sent"],0)
            sender.assert_not_called()
            delivery.refresh_from_db(); self.assertEqual((delivery.status,delivery.attempts),("pending",0))
            self.switch("email",paused=False,revision=1)
            self.assertEqual(notifications.dispatch_emails()["sent"],1)
            sender.assert_called_once()

    def test_all_queue_handlers_observe_pause_and_capture_request_correlation(self):
        request=RequestFactory().post("/fixture")
        request.user=self.owner; request.request_id=uuid4()
        request.principal=dict(workspace=str(self.workspace.pk),actor="fixture",role="reviewer")
        member=models.Membership.objects.get(workspace=self.workspace,user=self.owner)
        self.switch()
        for kind in jobs.KINDS:
            with self.assertRaises(service.Conflict): jobs.enqueue(request,member,kind,{},"fixture")
        self.assertFalse(models.BackgroundJob.objects.exists())
        self.switch(paused=False,revision=1)
        jobs.enqueue(request,member,"assessment",{},"fixture")
        self.assertEqual(models.BackgroundJob.objects.get().request_id,request.request_id)
