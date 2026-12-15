"""Fictional cryptographic dossiers; new auditor workflow contracts, no live mail."""
import io
import json
import zipfile
from datetime import timedelta
from uuid import uuid4
from django.utils import timezone
from django.test import override_settings
from backend import auditor, models as m, private_storage, service, signature_format as fmt, jobs, retention, notifications
from .test_audit_signatures import AuditSigningTests as SigningFixture


class AuditorWorkflowTests(SigningFixture):
    def make_report(self,*args,**kwargs):
        report,_=super().make_report(*args,**kwargs)
        content=b'Fictional original packet'
        manifest=dict(schema='audit-pack/1',report_id=str(report.pk),snapshot_sha256=report.snapshot_sha256,
            files=[dict(path='evidence.txt',sha256=service.digest(content),size=len(content))])
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as archive:
            archive.writestr('manifest.json',fmt.encoded(manifest));archive.writestr('evidence.txt',content)
        data=out.getvalue();pack=m.AuditPack.objects.get(report=report)
        pack.manifest=manifest;pack.blob=private_storage.store(str(report.workspace_id),data,'fixture',purpose='audit_pack')
        pack.sha256=service.digest(data);pack.size=len(data);pack.save()
        return report,data

    def call(self,path,body=None,method='GET',actor='reviewer',grant=None,status=200,wid=None,binary=False,key=None):
        client=self.clients[actor];headers={'HTTP_X_WORKSPACE_ID':str(wid or self.workspace.pk)}
        if grant:headers['HTTP_X_ACCESS_GRANT_ID']=str(grant)
        if key:headers['HTTP_IDEMPOTENCY_KEY']=key
        if method!='GET':headers['HTTP_X_CSRFTOKEN']=client.get('/v1/auth/csrf').json()['csrfToken']
        response=client.generic(method,path,data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type='application/octet-stream' if isinstance(body,bytes) else 'application/json',**headers)
        self.assertEqual(response.status_code,status,response.content[:2000])
        return response if binary else response.json()

    def workflow(self):
        self.internal()
        offer=self.call(self.base+'/dpco-handoffs',dict(grantee_user_id=self.users['partner'].pk,
            expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),identity=dict(name='Fictional auditor',organisation='Review Ltd',
            accreditation_reference='UNVERIFIED',verification_reference='Fictional customer identity review'),
            reason='Customer approved artifact review and returned documents',acknowledge_identity_review=True,
            enable_artifact_review=True,enable_deliverables=True),'POST','owner')
        self.accept(offer);self.offer_record=offer;self.ap=self.base+'/auditor/'+offer['id']
        self.call(self.base+'/export/download',actor='partner',grant=offer['grant']['id'],binary=True)
        return self.get()

    def ext(self,tail='',body=None,method='GET',**kwargs):
        return self.call(self.ap+tail,body,method,'partner',self.offer_record['grant']['id'],**kwargs)

    def get(self): return self.ext()

    def review(self,action='verified',note='Inspected this exact artifact',**kwargs):
        data=self.get();a=data['artifacts'][0]
        return self.ext('/artifacts/'+a['id']+'/review',dict(base_revision=data['revision'],action=action,note=note,
            submission_id=a['latest_submission_id']),'POST',**kwargs)

    def complete(self):
        data=self.review()
        return self.ext('/transition',dict(base_revision=data['revision'],action='complete',reason='Reviewed every exact artifact and limitations'),'POST')

    def declaration(self,kind='filing_receipt',raw=b'Fictional filing receipt',absent=False,key=None,**kwargs):
        data=self.get();body=dict(base_revision=data['revision'],kind=kind,filename='' if absent else kind+'.txt',
            sha256='' if absent else service.digest(raw),size=0 if absent else len(raw),period_start='2026-01-01',period_end='2026-06-30',
            issuer_reference='Fictional reference only',absence_reason='Not applicable in this fictional review; customer must assess' if absent else None)
        result=self.ext('/deliverables',body,'POST',key=key or uuid4().hex,**kwargs)
        return result,body

    def returned(self,kind='filing_receipt',raw=b'Fictional filing receipt'):
        row,_=self.declaration(kind,raw)
        result=self.ext('/deliverables/'+row['id']+'/content',raw,'PUT',status=202)
        self.assertEqual(jobs.perform_one('auditor-tests',self.workspace.pk),'succeeded')
        return next(d for d in self.get()['deliverables'] if d['id']==row['id'])

    def accept_return(self,row,outcome='accepted'):
        return self.call(self.ap+'/deliverables/'+row['id']+'/review',dict(base_revision=self.get()['revision'],outcome=outcome,
            reason='Independently inspected exact returned file and limitations',sha256=row['sha256']),'POST')

    def recommendation(self):
        data=self.get()
        return self.ext('/recommendations',dict(base_revision=data['revision'],artifact_id=data['artifacts'][0]['id'],deliverable_id=None,
            title='Improve historical record indexing',recommendation='Retain the exact historical records and review their index.'),'POST')

    def triage(self,rec,**changes):
        body=dict(base_revision=self.get()['revision'],action='accept',owner_user_id=self.users['author'].pk,
            due_date=(timezone.localdate()+timedelta(days=1)).isoformat(),existing_task_id=None,reason='Customer reviewed this advisory recommendation')
        body.update(changes)
        return self.call(self.ap+'/recommendations/'+rec['id']+'/triage',body,'POST'),body

    def test_inventory_is_exact_signed_manifest_and_old_pack_is_unchanged(self):
        before=self.archive;data=self.workflow()
        a=data['artifacts'][0]
        raw=self.ext('/artifacts/'+a['id']+'/download',binary=True).content
        self.assertEqual(service.digest(raw),a['snapshot']['sha256'])
        self.assertEqual(a['snapshot']['archive_sha256'],service.digest(before))
        self.review('comment','Question about the exact historical evidence')
        self.assertEqual(private_storage.pack_bytes(m.AuditPack.objects.get(report=self.report)),before)
        history=self.ext('/history')['events'];self.assertEqual(history[-1]['data']['artifact']['sha256'],service.digest(raw))

    def test_document_history_is_filtered_and_rejects_other_engagement_artifacts(self):
        data=self.workflow();selected=data['artifacts'][0]
        self.review('comment','Document-specific fictional question')
        self.ext('/transition',dict(base_revision=self.get()['revision'],action='request_changes',reason='Engagement-wide request'),'POST')
        history=self.ext('/history?artifact_id='+selected['id'])
        self.assertEqual(history['count'],1)
        self.assertEqual(history['events'][0]['data']['note'],'Document-specific fictional question')
        self.assertEqual(self.ext('/history')['count'],2)
        self.ext('/history?artifact_id=not-a-uuid',status=400)
        self.ext('/history?artifact_id='+str(uuid4()),status=404)
        second=self.offer()
        other=auditor.initialise(m.DPCOHandoff.objects.get(pk=second['id']),True).artifacts.get()
        self.ext('/history?artifact_id='+str(other.pk),status=404)

    def test_legacy_grants_do_not_gain_new_write_capabilities(self):
        offer=self.handoff()
        self.assertNotIn('auditor.review',offer['grant']['permissions'])
        self.call(self.base+'/auditor/'+offer['id']+'/transition',{},'POST','partner',offer['grant']['id'],status=403)
        self.assertFalse(m.AuditorEngagement.objects.exists())

    def test_cross_tenant_and_cross_handoff_access_are_denied(self):
        data=self.workflow()
        self.call(self.ap,actor='outsider',wid=self.foreign.pk,status=404)
        self.ext('/artifacts/'+str(uuid4())+'/download',status=404)
        self.call('/v1/assessments/'+self.case.pk+'/evidence/'+self.evidence.pk+'/original',actor='partner',grant=self.offer_record['grant']['id'],status=403)
        m.AccessGrant.objects.filter(pk=self.offer_record['grant']['id']).update(status='revoked',revoked_at=timezone.now())
        self.ext(status=403)

    def test_artifact_decision_revision_and_source_integrity(self):
        data=self.workflow();a=data['artifacts'][0]
        self.review('flagged','Unclear review scope')
        self.ext('/artifacts/'+a['id']+'/review',dict(base_revision=data['revision'],action='verified',note='Stale',submission_id=None),'POST',status=409)
        row=m.AuditorArtifact.objects.get(pk=a['id']);row.snapshot['sha256']='f'*64;row.save()
        self.ext('/artifacts/'+a['id']+'/download',status=409)

    def test_countersigning_requires_review_and_binds_review_receipt(self):
        self.workflow();self.challenge('partner',self.offer_record,status=409)
        data=self.complete();challenge=self.challenge('partner',self.offer_record)
        self.assertEqual(challenge['payload']['auditor_review_sha256'],data['completion_sha256'])
        proof=self.signed(challenge,'partner')
        self.call(self.base+'/signatures',proof,'POST','partner',self.offer_record['grant']['id'])
        self.review('comment','Attempt to change completed review',status=409)

    def test_new_artifact_comment_invalidates_an_issued_signing_challenge(self):
        self.workflow();self.complete();challenge=self.challenge('partner',self.offer_record)
        self.review('comment','A new unresolved question')
        self.call(self.base+'/signatures',self.signed(challenge,'partner'),'POST','partner',self.offer_record['grant']['id'],status=409)
        self.assertFalse(m.AuditSignature.objects.filter(kind='counter').exists())

    def test_delivery_declaration_does_not_rewrite_completed_artifact_review(self):
        self.workflow();completed=self.complete();self.declaration()
        self.assertEqual(auditor.countersign_receipt(m.DPCOHandoff.objects.get(pk=self.offer_record['id'])),completed['completion_sha256'])

    def test_clarification_and_customer_approved_exact_resubmission_history(self):
        self.workflow();state=self.review('clarification_requested','Supply the historical roster');a=state['artifacts'][0]
        url=self.ap+'/artifacts/'+a['id']+'/resubmit'
        self.call(url,dict(base_revision=state['revision'],evidence_id=self.evidence.pk,note='Reviewed exact replacement',approve_external_share=False),'POST',status=400)
        state=self.call(url,dict(base_revision=state['revision'],evidence_id=self.evidence.pk,note='Reviewed exact replacement',approve_external_share=True),'POST')
        sub=state['artifacts'][0]['submissions'][0]
        self.assertEqual(sub['filename'],self.evidence.filename)
        self.assertEqual(self.ext('/submissions/'+sub['id']+'/download',binary=True).content,b'Fictional reviewed evidence')
        self.review('verified')
        self.assertEqual(m.AuditorResubmission.objects.count(),1)
        self.assertFalse(m.Confirmation.objects.exists())

    def test_returned_document_quarantine_customer_review_and_hash_checks(self):
        self.workflow();row,body=self.declaration();url='/deliverables/'+row['id']
        self.ext(url+'/content',b'wrong','PUT',status=400)
        self.ext(url+'/content',b'Fictional filing receipt','PUT',status=202)
        self.ext(url+'/download',status=409)
        self.call(self.ap+url+'/review',dict(base_revision=self.get()['revision'],outcome='accepted',reason='Too early',sha256=row['sha256']),'POST',status=409)
        self.assertEqual(jobs.perform_one('auditor-tests',self.workspace.pk),'succeeded')
        self.accept_return(row)
        self.assertEqual(self.ext(url+'/download',binary=True).content,b'Fictional filing receipt')
        self.ext(url+'/review',{},'POST',status=403)

    def test_returned_declaration_idempotency_and_version_history(self):
        self.workflow();row,body=self.declaration(key='fixed')
        self.assertEqual(self.ext('/deliverables',body,'POST',key='fixed')['id'],row['id'])
        self.ext('/deliverables',dict(body,filename='different.txt'),'POST',key='fixed',status=409)
        newer,_=self.declaration()
        self.assertEqual(newer['version'],2);self.assertNotEqual(newer['id'],row['id'])

    def test_clean_scan_without_successful_processing_cannot_release_a_return(self):
        self.workflow();row=self.returned()
        record=m.AuditorDeliverable.objects.get(pk=row['id'])
        m.BackgroundJob.objects.filter(pk=record.job_id).update(status='failed',error_code='invalid_inputs')
        self.ext('/deliverables/'+row['id']+'/download',status=409)
        self.call(self.ap+'/deliverables/'+row['id']+'/review',dict(base_revision=self.get()['revision'],outcome='accepted',
            reason='Failed processing must remain blocked',sha256=row['sha256']),'POST',status=409)

    def test_revoked_auditor_cannot_run_a_queued_delivery_scan(self):
        self.workflow();row,_=self.declaration();self.ext('/deliverables/'+row['id']+'/content',b'Fictional filing receipt','PUT',status=202)
        m.AccessGrant.objects.filter(pk=self.offer_record['grant']['id']).update(status='revoked',revoked_at=timezone.now())
        self.assertEqual(jobs.perform_one('auditor-tests',self.workspace.pk),'failed')
        self.assertEqual(m.AuditorDeliverable.objects.get(pk=row['id']).blob.state,'quarantined')

    def test_absence_declarations_return_manifest_and_filing_remain_separate(self):
        self.workflow()
        for kind in auditor.KINDS:
            row,_=self.declaration(kind,absent=True);self.accept_return(row)
        sealed=self.call(self.ap+'/returns',dict(base_revision=self.get()['revision'],reason='Customer reviewed all explicit absences'),'POST')
        raw=self.call(self.ap+'/manifests/'+sealed['id'],binary=True).content
        self.assertEqual(service.digest(raw),sealed['sha256'])
        self.assertFalse(m.AuditorFilingAssertion.objects.exists())

    def test_filing_is_an_explicit_customer_assertion_over_accepted_receipt(self):
        self.workflow();row=self.returned();self.accept_return(row)
        self.assertFalse(m.AuditorFilingAssertion.objects.exists())
        result=self.call(self.ap+'/deliverables/'+row['id']+'/filing',dict(base_revision=self.get()['revision'],sha256=row['sha256'],
            status='filed',reason='Customer inspected the issuer reference and receipt'),'POST')
        self.assertEqual(result['filing_assertions'][0]['sha256'],row['sha256'])

    def test_recommendation_triage_is_idempotent_and_not_an_assessment_finding(self):
        self.workflow();rec=self.recommendation();result,body=self.triage(rec)
        repeated=self.call(self.ap+'/recommendations/'+rec['id']+'/triage',body,'POST')
        self.assertEqual(result['task_id'],repeated['task_id'])
        self.call(self.ap+'/recommendations/'+rec['id']+'/triage',dict(body,reason='Changed decision'),'POST',status=409)
        self.assertEqual(m.AuditorTask.objects.count(),1);self.assertFalse(m.RemediationTask.objects.exists());self.assertFalse(m.Run.objects.exists())
        self.assertTrue(m.Notification.objects.filter(data__auditor_task_id=result['task_id']).exists())

    def test_advisory_fix_review_is_independent_and_rejects_superseded_evidence(self):
        self.workflow();rec=self.recommendation();result,_=self.triage(rec);url='/v1/auditor-tasks/'+result['task_id']
        task=self.call(url)
        task=self.call(url,dict(base_revision=task['revision'],action='submit_fix',reason='Added a reviewed index',evidence_ids=[self.evidence.pk]),'POST','author')
        self.call(url,dict(base_revision=task['revision'],action='close',reason='Self approval'),'POST','author',status=403)
        closed=self.call(url,dict(base_revision=task['revision'],action='close',reason='Independent customer inspection'),'POST')
        self.assertEqual(closed['status'],'closed');self.assertEqual(closed['origin'],'auditor_recommendation')
        self.assertFalse(m.Run.objects.exists());self.assertFalse(m.Confirmation.objects.exists())
        self.ext('/recommendations/'+rec['id']+'/triage',{},'POST',status=403)

    def test_returned_hold_blocks_download_and_retention_preview_discloses_report(self):
        self.workflow();row=self.returned();self.accept_return(row)
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[],export_ids=[row['id']]))
        target=next(t for t in preview['targets'] if t['target_id']==row['id'])
        self.assertEqual(target['kind'],'auditor_deliverable');self.assertIn(str(self.report.pk),target['references']['report_ids'])
        self.call(self.ap+'/deliverables/'+row['id']+'/scan',dict(base_revision=self.get()['revision'],action='hold',reason='Customer security hold'),'POST')
        self.ext('/deliverables/'+row['id']+'/download',status=409)

    def sealed_returns(self):
        row=self.returned();self.accept_return(row)
        for kind in auditor.KINDS[1:]:
            absent,_=self.declaration(kind,absent=True);self.accept_return(absent)
        self.call(self.ap+'/returns',dict(base_revision=self.get()['revision'],reason='Reviewed provided receipt and three explicit absences'),'POST')
        return row

    def test_sealed_return_annex_validates_current_approval_and_preserves_independence(self):
        from backend.delegation import using as authority
        self.workflow();row=self.sealed_returns()
        with authority(None):
            records,actors=auditor.annex(str(self.workspace.pk),[self.offer_record['id']])
            ref=records[0]['files'][0]
            self.assertEqual(auditor.annex_file(str(self.workspace.pk),ref),b'Fictional filing receipt')
        self.assertIn('user:'+str(self.users['partner'].pk),actors)
        self.accept_return(row,'withdrawn')
        with authority(None),self.assertRaises(service.Conflict): auditor.annex_file(str(self.workspace.pk),ref)

    def test_returned_deletion_preview_includes_copied_audit_and_workspace_exports(self):
        self.workflow();row=self.sealed_returns()
        returned=m.AuditorDeliverable.objects.get(pk=row['id'])
        snapshot=dict(evidence=[],assessment_runs=[],record_coverage=dict(auditor_records=[dict(files=[dict(id=row['id'])])]))
        report=m.ComplianceReport.objects.create(workspace=self.workspace,title='Fictional return annex',request_hash=uuid4().hex,
            snapshot=snapshot,snapshot_sha256=service.digest(service.canonical(snapshot).encode()),created_by='fixture')
        raw=b'Fictional cached returned file';blob=private_storage.store(str(self.workspace.pk),raw,'fixture',purpose='audit_pack')
        pack=m.AuditPack.objects.create(report=report,manifest={},archive=b'',blob=blob,sha256=blob.sha256,size=len(raw),created_by='fixture')
        job=m.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.users['owner'],execution_user=self.users['owner'],
            kind='workspace_export',fingerprint=uuid4().hex,payload={},status='succeeded')
        export=m.WorkspaceExport.objects.create(workspace=self.workspace,job=job,lifecycle_revision=1,source_fingerprint='a'*64,
            allow_omissions=True,created_by='fixture',content_status='available',sha256='b'*64,size=3,
            inventory=dict(included_audit_pack_ids=[str(pack.pk)]))
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[],export_ids=[row['id']]))
        self.assertEqual({t['target_id'] for t in preview['targets']},{row['id'],str(pack.pk),str(export.pk)})
        m.LegalHold.objects.create(workspace=self.workspace,scope='report',target_id=str(report.pk),reason='Fictional review hold',created_by='fixture')
        preview=retention.manifest(str(self.workspace.pk),dict(evidence_ids=[],export_ids=[row['id']]))
        self.assertIn('legal_hold',next(t for t in preview['targets'] if t['target_id']==row['id'])['blockers'])

    def test_absence_declaration_rejects_boolean_size_and_null_filename(self):
        self.workflow();_,body=self.declaration(absent=True)
        for bad in (dict(body,size=False),dict(body,filename=None),dict(body,sha256=None)):
            bad['base_revision']=self.get()['revision']
            self.ext('/deliverables',bad,'POST',key=uuid4().hex,status=400)

    def test_new_customer_membership_invalidates_external_independence(self):
        self.workflow();m.Membership.objects.create(workspace=self.workspace,user=self.users['partner'],role='reviewer')
        self.ext(status=403)

    def test_superseded_advisory_fix_requires_a_fresh_submission(self):
        self.workflow();rec=self.recommendation();result,_=self.triage(rec);url='/v1/auditor-tasks/'+result['task_id']
        task=self.call(url)
        task=self.call(url,dict(base_revision=task['revision'],action='submit_fix',reason='Submitted original fix',evidence_ids=[self.evidence.pk]),'POST','author')
        m.Evidence.objects.create(id=uuid4().hex,case=self.case,filename=self.evidence.filename,seq=self.evidence.seq+1,
            digest=self.evidence.digest,original=b'',blob=self.evidence.blob,status='extracted',actor='fixture',created=timezone.now().isoformat())
        self.call(url,dict(base_revision=task['revision'],action='close',reason='Old version cannot close'),'POST',status=409)
        self.assertEqual(m.AuditorTask.objects.get(pk=result['task_id']).status,'awaiting_review')

    def test_fix_uploader_cannot_close_an_advisory_task_submitted_by_someone_else(self):
        self.workflow();rec=self.recommendation();result,_=self.triage(rec);url='/v1/auditor-tasks/'+result['task_id']
        m.Evidence.objects.filter(pk=self.evidence.pk).update(actor='user:'+str(self.users['reviewer'].pk))
        task=self.call(url)
        task=self.call(url,dict(base_revision=task['revision'],action='submit_fix',reason='Another person submitted this fix',evidence_ids=[self.evidence.pk]),'POST','author')
        self.call(url,dict(base_revision=task['revision'],action='close',reason='Uploader must remain independent'),'POST',status=403)
        closed=self.call(url,dict(base_revision=task['revision'],action='close',reason='Independent owner inspected the exact fix'),'POST','owner')
        self.assertEqual(closed['status'],'closed')

    def test_customer_auditor_decisions_require_recent_authentication(self):
        from unittest.mock import patch
        self.workflow();row,_=self.declaration(absent=True);revision=self.get()['revision']
        with override_settings(SECURITY_ENFORCE_REAUTH=True),patch('backend.security.recent',return_value=False):
            self.call(self.ap+'/deliverables/'+row['id']+'/review',dict(base_revision=revision,outcome='accepted',
                reason='Stale customer session',sha256=row['sha256']),'POST',status=403)

    def test_recovered_return_requires_rescan_and_fresh_customer_acceptance(self):
        self.workflow();row=self.returned();self.accept_return(row)
        m.AuditorDeliverable.objects.filter(pk=row['id']).update(content_status='recovery_review')
        self.ext('/deliverables/'+row['id']+'/download',status=409)
        self.call(self.ap+'/deliverables/'+row['id']+'/scan',dict(base_revision=self.get()['revision'],action='rescan',reason='Explicit post-restore security review'),'POST')
        self.assertEqual(jobs.perform_one('auditor-tests',self.workspace.pk),'succeeded')
        restored=m.AuditorDeliverable.objects.get(pk=row['id'])
        self.assertEqual(auditor.outcome(restored),'returned')
        self.accept_return(row)
        self.assertEqual(auditor.outcome(restored),'accepted')

    def test_upload_incident_control_excludes_and_fences_returned_file_jobs(self):
        from backend import incident_controls
        self.workflow();row,_=self.declaration();response=self.ext('/deliverables/'+row['id']+'/content',b'Fictional filing receipt','PUT',status=202)
        m.OperationalControl.objects.create(scope=str(self.workspace.pk),service='uploads',paused=True)
        job=m.AuditorDeliverable.objects.get(pk=row['id']).job
        self.assertFalse(incident_controls.ready_queryset(m.BackgroundJob.objects.filter(pk=job.pk)).exists())
        job.status='running';job.save()
        blob=m.AuditorDeliverable.objects.get(pk=row['id']).blob
        blob.state='scanning';blob.save()
        result=incident_controls.fence_running(str(self.workspace.pk),'uploads')
        self.assertEqual(result['running_jobs_fenced'],1)
        self.assertEqual(result['scans_fenced'],1)
        blob.refresh_from_db();self.assertEqual(blob.state,'quarantined')

    def test_advisory_deadline_reminders_are_opt_out_aware_and_deduplicated(self):
        self.workflow();rec=self.recommendation();self.triage(rec)
        first=auditor.generate_reminders(self.workspace.pk);second=auditor.generate_reminders(self.workspace.pk)
        self.assertEqual(first['created'],1);self.assertEqual(second['created'],0)
        m.NotificationPreference.objects.create(workspace=self.workspace,user=self.users['author'],deadline_reminders=False)
        self.assertEqual(auditor.generate_reminders(self.workspace.pk)['eligible'],0)


def load_tests(loader,standard_tests,pattern):
    # Reuse the cryptographic fixture without rerunning its inherited test methods here.
    import unittest
    return unittest.TestSuite(AuditorWorkflowTests(name) for name in AuditorWorkflowTests.__dict__ if name.startswith('test_'))
