"""Behavioural evidence contracts and API integration for the final 14 control IDs."""
import copy
import io
import json
import unittest
from types import SimpleNamespace
from django.test import SimpleTestCase, override_settings
from pypdf import PdfReader
from backend import catalogue_rules as cr, catalogue_contracts as cc, rules, privacy_sources as sources, models as m, library, service
from backend.evidence import Invalid
from .catalogue_packets import packet, confirmed, SCOPE
from .test_shared_compliance import SharedComplianceTests

class CatalogueRuleTests(SimpleTestCase):
    def run_packet(self,code,focus,rows=None):
        case=dict(SCOPE,control=code,requirement_key=focus)
        return cr.evaluate(code,confirmed(packet(code,focus) if rows is None else rows,case),case)
    def status(self,findings,check='operation'): return [f['status'] for f in findings if f['check']==check]

    def test_all_29_separate_requirements_accept_complete_fictional_packets(self):
        for code,keys in cc.REQUIREMENTS.items():
            for focus in keys:
                with self.subTest(code=code,focus=focus):
                    findings=self.run_packet(code,focus)
                    self.assertEqual(self.status(findings),['evidenced'],findings)
                    self.assertTrue(all(f['citations'] for f in findings))

    def test_every_missing_secondary_fact_stays_open(self):
        for code,keys in cc.REQUIREMENTS.items():
            for focus in keys:
                rows=packet(code,focus)
                for kind in set(r['kind'] for r in rows)-{'catalogue_scope','catalogue_population',cc.PRIMARY[code]}:
                    with self.subTest(code=code,focus=focus,missing=kind):
                        result=self.run_packet(code,focus,[r for r in rows if r['kind']!=kind])
                        self.assertNotEqual(self.status(result),['evidenced'])

    def test_zero_wrong_actor_missing_owner_or_orphan_cannot_pass_any_control(self):
        for code,keys in cc.REQUIREMENTS.items():
            focus=keys[0]
            for mutation in ('zero','actor','owner','orphan','duplicate'):
                with self.subTest(code=code,mutation=mutation):
                    rows=packet(code,focus)
                    if mutation=='zero': rows=[r for r in rows if r['kind'] in {'catalogue_scope','catalogue_population'}]; rows[-1]['item_count']=0
                    elif mutation=='actor': rows[0]['actor']='unreviewed_actor'
                    elif mutation=='owner': rows[0]['owner']='unknown'
                    elif mutation=='orphan':
                        if len(rows)>3: rows[-1]['item']='unlisted'
                        else: rows[1]['item_count']=2
                    else: rows.append({**rows[2],next(k for k in cc.FACTS[cc.PRIMARY[code]]['fields'] if k!='item'):'conflicting-value'})
                    try: result=self.run_packet(code,focus,rows)
                    except Invalid: continue
                    self.assertNotEqual(self.status(result),['evidenced'])

    def test_specific_domain_shortcuts_are_rejected(self):
        mutations=[
            ('C01','permission_reconciliation','permission_record','entity','Other company'),
            ('C01','permission_reconciliation','permission_record','activity','Other activity'),
            ('C01','permission_reconciliation','permission_review','outcome','outside_scope'),
            ('C05','transfer_basis','transfer_basis_record','recipient','Other recipient'),
            ('C05','transfer_basis','transfer_onward_basis','destination','Other country'),
            ('C05','transfer_basis','transfer_basis_record','reviewed_on','2026-06-15'),
            ('C05','transfer_map','transfer_flow','onward_count',2),
            ('C13','supplier_operation','supplier_exercise','participation','vendor_only'),
            ('C13','supplier_operation','supplier_exercise','measured_seconds',301),
            ('C13','supplier_operation','supplier_review','issue_count',1),
            ('C16','self_assessment_submission','regulatory_submission','authority','SEC'),
            ('C16','self_assessment_submission','regulatory_submission','payload_sha256','9'*64),
            ('C16','self_assessment_submission','regulatory_submission','period_start','2026-05-01'),
            ('C16','self_assessment_submission','regulatory_submission','status','draft'),
            ('C16','self_assessment_submission','regulatory_submission','submitted_at','2026-06-20T09:00:00+01:00'),
            ('C18','api_data_handling','api_field_trace','synthetic','no'),
            ('C18','api_data_handling','api_path','field_count',2),
            ('C18','endpoint_protection','api_protection','tested_at','2026-06-09T09:00:00+01:00'),
            ('C19','algorithm_testing','algorithm_test','actual','Wrong result'),
            ('C19','algorithm_testing','algorithm_test','release_version','v2'),
            ('C19','algorithm_testing','algorithm_test','tested_at','2026-06-11T09:00:00+01:00'),
            ('C19','algorithm_monitoring','algorithm_monitor','reviewer_role','internal'),
            ('C19','algorithm_monitoring','algorithm_schedule','expected_samples',2),
            ('C20','platform_capacity','capacity_result','units','seconds'),
            ('C20','platform_capacity','capacity_result','measured',101),
            ('C20','platform_assurance','platform_assurance_review','report_kind','design_as_of'),
            ('C20','platform_assurance','platform_assurance_review','assessor_role','internal'),
            ('C20','communications_backup','backup_restore_check','integrity_result','mismatch'),
            ('C21','platform_risk_review','asset_platform_risk','service_role','custodian'),
            ('C21','platform_monitoring','platform_risk_monitor','outcome','open'),
            ('C22','customer_requests','usage_statement_request','request_type','other'),
            ('C22','customer_requests','usage_statement_response','sent_at','2026-06-11T09:00:01+01:00'),
            ('C22','customer_requests','usage_statement_response','completeness','incomplete'),
            ('C23','channel_operation','channel_check','operator_role','merchant'),
            ('C23','channel_operation','channel_population','topic_count',2),
            ('C23','channel_responsibility','channel_assignment','subclause_ref',cc.page('B07',17)),
            ('C23','channel_operation','channel_check','asset','other'),
            ('C24','new_product_review','scheme_review','reviewed_at','2026-06-16T09:00:00+01:00'),
            ('C24','existing_product_review','scheme_schedule','review_count',2),
            ('C24','new_product_review','scheme_action','verification_ref','unknown'),
            ('C25','card_scope','card_scope_review','scope_status','excluded'),
            ('C25','segmentation_review','segmentation_test','result','reachable'),
            ('C25','segmentation_review','segmentation_test','tested_at','2026-06-09T09:00:00+01:00'),
            ('C28','retention_preservation','records_disposition','disposition','deleted'),
            ('C28','record_release','record_delivery','recipient','Unauthorised recipient'),
            ('C28','record_release','record_delivery','record_sha256','9'*64),
            ('C28','record_release','custody_event','event_sha256','9'*64),
            ('C29','custody_scope','custody_approval','role','daop'),
            ('C29','custody_scope','custody_removal','observed_state','present'),
            ('C29','supplier_safeguards','custody_safeguard','supplier','Other supplier'),
            ('C29','supplier_safeguards','custody_risk_review','issue_count',1),
        ]
        for code,focus,kind,key,value in mutations:
            with self.subTest(code=code,kind=kind,field=key):
                rows=packet(code,focus); next(r for r in rows if r['kind']==kind)[key]=value
                self.assertNotEqual(self.status(self.run_packet(code,focus,rows)),['evidenced'])

    def test_validation_rejects_cross_requirement_invalid_hash_counts_and_future_events(self):
        code,focus='C16','self_assessment_design'; case=dict(SCOPE,control=code,requirement_key=focus)
        for key,value in [('questionnaire_sha256','not-a-hash'),('requested_at','2026-06-21T09:00:00+01:00')]:
            rows=packet(code,focus); next(r for r in rows if r['kind']=='regulatory_request')[key]=value
            with self.assertRaises(Invalid): confirmed(rows,case)
        for count in (True,-1,5001,'1.5'):
            rows=packet(code,focus); rows[1]['item_count']=count
            with self.assertRaises(Invalid): confirmed(rows,case)
        rows=packet('C05','transfer_basis')
        with self.assertRaises(Invalid): confirmed(rows,dict(SCOPE,control='C05',requirement_key='transfer_map'))

    def test_effective_time_not_wrapper_timestamp_selects_test_observations(self):
        rows=packet('C18','endpoint_protection'); original=next(r for r in rows if r['kind']=='api_protection')
        rows.append({**original,'tested_at':'2026-06-12T09:00:00+01:00','result':'gap'})
        original['at']='2026-06-21T09:00:00+01:00'
        self.assertNotEqual(self.status(self.run_packet('C18','endpoint_protection',rows)),['evidenced'])
        rows.append({**original,'tested_at':'2026-06-12T09:00:00+01:00','result':'supported'})
        self.assertNotEqual(self.status(self.run_packet('C18','endpoint_protection',rows)),['evidenced'])

    def test_retests_keep_history_and_reject_changed_objectives(self):
        case=dict(SCOPE,control='C20',requirement_key='platform_capacity')
        facts=confirmed(packet('C20','platform_capacity'),case); baseline=dict(case=case,facts=facts,findings=cr.evaluate('C20',facts,case))
        task=SimpleNamespace(gap_snapshot=dict(kind='capacity_result',target=dict(item='I1',metric='latency')))
        changed=copy.deepcopy(baseline)
        for r in changed['facts']: r['version']='replacement-upload'
        self.assertTrue(cr.resolution(task,baseline,changed)[0])
        for mode in ('delete','relax','change_scope'):
            changed=copy.deepcopy(baseline)
            if mode=='delete': changed['facts'].pop()
            elif mode=='relax':
                row=next(r for r in facts if r['kind']=='capacity_target'); changed['facts'].append({**row,'target_max':1000,'at':'2026-06-21T09:00:00+01:00'})
            else: changed['case']['requirement_key']='platform_assurance'
            self.assertFalse(cr.resolution(task,baseline,changed)[0])

    def test_old_operating_events_do_not_become_current_by_reuploading(self):
        for code,focus,kind,key in [
            ('C13','supplier_operation','supplier_exercise','performed_at'),
            ('C18','endpoint_protection','api_protection','tested_at'),
            ('C19','algorithm_monitoring','algorithm_monitor','observed_at'),
            ('C20','platform_capacity','capacity_result','tested_at'),
            ('C21','platform_monitoring','platform_risk_monitor','detected_at'),
            ('C22','customer_requests','usage_statement_response','sent_at'),
            ('C23','channel_operation','channel_check','performed_at'),
            ('C25','segmentation_review','segmentation_test','tested_at'),
            ('C28','retention_preservation','records_disposition','occurred_at')]:
            with self.subTest(code=code):
                rows=packet(code,focus); next(r for r in rows if r['kind']==kind)[key]='2026-05-31T20:00:00+01:00'
                self.assertNotEqual(self.status(self.run_packet(code,focus,rows)),['evidenced'])

@override_settings(SECURITY_API_LIMITS={k:(5000,3600) for k in ('uploads','assessments','exports','downloads','auth','factor')})
class CatalogueApiTests(SharedComplianceTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        manifest=json.loads((library.ROOT/'library/sources.json').read_text(encoding='utf-8-sig'))
        needed=set(sources.required(list(cc.REQUIREMENTS)).values())
        for sha in {pid.split('/')[0] for pid in needed}:
            url,meta=next((u,v) for u,v in manifest.items() if v.get('sha256')==sha and not v.get('error'))
            data=(library.ROOT/'library'/meta['file']).read_bytes()
            if service.digest(data)!=sha: raise AssertionError('Archive checksum mismatch')
            edition,_=m.Edition.objects.get_or_create(pk=sha,defaults=dict(title=meta['title'],ids=meta['ids'],format='.html' if meta['file'].endswith('.html') else '.pdf',quality='research_copy',original=data))
            reader=None
            for pid in sorted(x for x in needed if x.startswith(sha+'/')):
                if m.Passage.objects.filter(pk=pid).exists(): continue
                loc=pid.split('/',1)[1]
                if loc=='web':
                    parser=library.Visible(); parser.feed(data.decode('utf-8')); body='\n'.join(parser.parts); page=None
                else:
                    reader=reader or PdfReader(io.BytesIO(data)); page=int(loc.split(':')[1]); body=reader.pages[page-1].extract_text()
                m.Passage.objects.create(pk=pid,edition=edition,page=page,locator=loc,text=body,quality='extracted')
            m.Retrieval.objects.get_or_create(url=url,date=meta['retrieved_utc'],defaults=dict(resolved=url,filename=meta['file'],hash=sha))
        for code in cc.REQUIREMENTS: m.Control.objects.create(id=code,title=code,mapping='Reviewed catalogue evidence',owner_evidence='',procedure='')

    def setUp(self):
        super().setUp(); self.publications={}
    def publish(self,code):
        if code in self.publications: return self.publications[code]
        package=self.call('/library/publications',dict(controls=[code],effective_from='2025-09-19',effective_until=None,date_basis='Fictional selected period, not universal legal effectiveness',reason='Fictional source mapping',source_passage_ids=sources.required([code])),'POST',actor='editor')
        result=self.call(f"/library/publications/{package['id']}/publish",dict(sha256=package['sha256'],reason='Independent fictional source review',acknowledge_source_review=True),'POST',actor='publisher')
        self.publications[code]=result; return result
    def new_case(self,code,focus):
        return self.call('/assessments',dict(self.scope,control=code,requirement_key=focus,publication_id=self.publish(code)['id']),'POST')['id']
    def run_packet(self,code,focus,rows=None):
        cid=self.new_case(code,focus); evidence=self.upload(cid,packet(code,focus,self.scope) if rows is None else rows)
        return cid,evidence,self.assess(cid)

    def test_all_control_apis_publish_confirm_and_preserve_separate_requirements(self):
        for code,keys in cc.REQUIREMENTS.items():
            for focus in keys:
                with self.subTest(code=code,focus=focus):
                    cid,evidence,result=self.run_packet(code,focus)
                    self.assertEqual([f['status'] for f in result['findings'] if f['check']=='operation'],['evidenced'],result['findings'])
                    self.assertEqual(result['requirement_key'],focus); self.assertEqual(result['legal_review'],'pending')
                    self.assertEqual(result['rule_checked']['source'],cc.BOUNDARIES[code])
                    requirement=self.new_requirement(cid,sorted(cr.requirement_sources(code,focus,result['evidence_found']))[0])
                    self.assertEqual(self.get(requirement)['lifecycle']['status'],'not_assessed')
                    self.call('/compliance/requirements?requirement_key='+focus)

    def test_no_automatic_confirmation_or_human_approval_and_withdrawal_blocks_accept(self):
        cid=self.new_case('C05','transfer_basis'); self.upload(cid,packet('C05','transfer_basis',self.scope))
        preview=self.call(f'/assessments/{cid}/evaluate',{},'POST')
        self.assertIsNone(preview['run_id']); self.assertTrue(preview['confirmation_input']['facts'])
        result=self.assess(cid); path=f"/assessments/{cid}/runs/{result['run_id']}/review"
        body=dict(outcome='accepted',reason='Independent reviewed transfer evidence')
        self.call(path,body,'POST',actor='other',status=400)
        body['acknowledge_catalogue_review']=True
        self.call(path,body,'POST',status=403)
        p=self.publications['C05']
        self.call(f"/library/publications/{p['id']}/withdraw",dict(sha256=p['sha256'],reason='Fictional withdrawal'),'POST',actor='publisher')
        self.call(path,body,'POST',actor='other',status=409)

    def test_scoped_permissions_tenant_boundary_and_audit_pack(self):
        import zipfile
        cid,evidence,result=self.run_packet('C22','customer_requests')
        self.call(f'/assessments/{cid}',actor='outsider',wid=self.foreign.pk,status=404)
        self.call(f'/assessments/{cid}/evaluate',{},'POST',actor='viewer',status=403)
        grant=self.grant([cid],['assessments.read','evidence.read'])
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor='partner',grant=grant)
        self.call(f'/assessments/{self.a}/runs',actor='partner',grant=grant,status=404)
        report=self.call('/reports',dict(title='Fictional lending evidence',run_ids=[result['run_id']]),'POST')
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report['snapshot_sha256'],outcome='approved',reason='Independent export review',acknowledge_limitations=True),'POST',actor='other')
        pack=self.call(f"/reports/{report['id']}/export",{},'POST')
        archive=zipfile.ZipFile(io.BytesIO(self.call(pack['download_url'].removeprefix('/v1'),binary=True).content))
        self.assertIn('sources/'+cc.EDITIONS['F01']+'.pdf',archive.namelist())
        for entry in pack['manifest']['files']: self.assertEqual(service.digest(archive.read(entry['path'])),entry['sha256'])

    def test_source_profiles_expose_holds_and_page_number_only_is_not_publishable(self):
        profiles=self.call('/library/publications/candidates',actor='editor')['control_profiles']
        for code in cc.REQUIREMENTS: self.assertEqual(profiles[code]['legal_review'],'pending')
        source=m.Passage.objects.get(pk=cc.SOURCES['C01']['perimeter_inventory']); source.text='7'; source.save()
        self.call('/library/publications',dict(controls=['C01'],effective_from='2025-09-19',effective_until=None,date_basis='Fictional',reason='Not meaningful native text',source_passage_ids=sources.required(['C01'])),'POST',actor='editor',status=400)

    def test_requirements_bind_actual_sec_authority_and_channel_actor(self):
        from datetime import timedelta
        from django.utils import timezone
        for code,focus,good,bad in [('C01','permission_reconciliation',cc.page('S01',157),cc.page('P01',7)),
                ('C23','channel_responsibility',cc.page('B07',17),cc.page('B07',14)),
                ('C16','self_assessment_submission',cc.page('S06','web'),cc.page('B04',1))]:
            with self.subTest(code=code):
                self.scope={**self.scope,'start':'2026-11-01','end':'2026-11-30'}
                rows=packet(code,focus,self.scope)
                for r in rows:
                    for key,value in r.items():
                        if isinstance(value,str) and value.startswith('2026-06-'): r[key]=value.replace('2026-06-','2026-11-',1)
                if code=='C23':
                    for r in rows:
                        if r['kind']=='catalogue_scope': r['actor']='ptsp'
                        if 'operator_role' in r: r['operator_role']='ptsp'
                        if 'subclause_ref' in r: r['subclause_ref']=good
                if code=='C16':
                    for r in rows:
                        if r['kind']=='catalogue_scope': r['actor']='capital_market_operator'; r['authority']='SEC'
                        if 'authority' in r: r['authority']='SEC'
                        if 'period_start' in r: r['period_start']='2026-10-01'; r['period_end']='2026-10-31'
                        if r['kind']=='regulatory_request': r['requested_at']='2026-11-02T09:00:00+01:00'; r['due_at']='2026-11-05T17:00:00+01:00'
                        if 'approved_at' in r: r['approved_at']='2026-11-03T09:00:00+01:00'
                        if 'submitted_at' in r: r['submitted_at']='2026-11-04T09:00:00+01:00'
                cid,_,result=self.run_packet(code,focus,rows)
                self.assertEqual([f['status'] for f in result['findings'] if f['check']=='operation'],['evidenced'])
                body=dict(assessment_id=cid,source_passage_id=bad,title='Wrong route',owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=2)).isoformat(),reason='Fictional route test')
                self.call('/compliance/requirements',body,'POST',status=400)
                row=self.new_requirement(cid,good); self.assertEqual(row['source_passage_id'],good)

    def test_missing_evidence_task_retest_review_and_close(self):
        from datetime import timedelta
        from django.utils import timezone
        code,focus='C18','endpoint_protection'
        rows=[r for r in packet(code,focus,self.scope) if r['kind']!='api_protection']
        cid,_,result=self.run_packet(code,focus,rows)
        index=next(n for n,g in enumerate(result['missing_evidence']) if g['kind']=='api_protection')
        task=self.call(f"/assessments/{cid}/runs/{result['run_id']}/tasks",dict(owner_user_id=self.contributor.pk,due_date=(timezone.localdate()+timedelta(days=2)).isoformat(),gap_indices=[index]),'POST')['tasks'][0]
        fixed=self.new_case(code,focus); self.upload(fixed,packet(code,focus,self.scope),actor='contributor'); self.assess(fixed)
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task['revision'],assessment_id=fixed,evidence_versions=[e['id'] for e in self.call(f'/assessments/{fixed}/evidence')],note='Added missing attributed endpoint check'),'POST',actor='contributor')
        sid=task['submissions'][-1]['id']
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task['revision']),'POST')
        self.assertTrue(task['submissions'][-1]['retest']['resolved'])
        body=dict(base_revision=task['revision'],outcome='accept',reason='Independent scoped fix review')
        self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,'POST',actor='other',status=400)
        body['acknowledge_catalogue_review']=True
        self.assertEqual(self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,'POST',actor='other')['status'],'closed')

    def test_human_met_remains_separate_from_technical_result_and_legal_review(self):
        from datetime import timedelta
        from django.utils import timezone
        cid,evidence,result=self.run_packet('C05','transfer_basis')
        row=self.link(self.new_requirement(cid,cc.SOURCES['C05']['transfer_basis']),evidence); req=row['id']; path=f'/compliance/requirements/{req}/lifecycle'
        self.call(path,dict(base_revision=row['revision'],status='evidence_submitted',reason='Submitted scoped evidence',run_id=None,review_due_on=None,review_basis='',acknowledge_scope=True),'POST',actor='other')
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome='accepted',reason='Independent selected transfer evidence review',acknowledge_catalogue_review=True),'POST',actor='other')
        row=self.call(f'/compliance/requirements/{req}')
        row=self.call(f'/compliance/requirements/{req}/reviews',dict(base_revision=row['revision'],assertion='Selected direct and onward mechanisms have cited reviewed support',outcome='supported',reason='Independent evidence sufficiency review',citations=[dict(version=evidence['id'],locator='record:1')],run_id=result['run_id']),'POST',actor='other')
        decision=self.call(path,dict(base_revision=row['revision'],status='met',reason='Independent scoped progress approval',run_id=result['run_id'],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis='Fictional reviewed cycle',acknowledge_scope=True),'POST',actor='other')
        self.assertEqual(decision['status'],'met')
        self.assertEqual(self.call(f'/compliance/requirements/{req}')['legal_review'],'pending')

    def test_csv_job_intake_and_discoverable_evidence_contracts(self):
        import csv
        from backend import jobs
        cid=self.new_case('C16','self_assessment_submission'); rows=packet('C16','self_assessment_submission',self.scope)
        output=io.StringIO(); writer=csv.DictWriter(output,fieldnames=sorted({k for r in rows for k in r})); writer.writeheader(); writer.writerows(rows)
        job=self.call(f'/assessments/{cid}/evidence/jobs?filename=fictional-submission.csv',output.getvalue().encode(),'POST',status=202)
        jobs.perform_one('fictional-catalogue-worker')
        state=self.call('/jobs/'+job['id']); self.assertEqual(state['status'],'succeeded',state)
        result=self.assess(cid); self.assertEqual([r['status'] for r in result['findings'] if r['check']=='operation'],['evidenced'])
        controls=self.call('/library/controls'); selected=[r for r in controls if r['id'] in cc.REQUIREMENTS]
        self.assertEqual(len(selected),14)
        self.assertTrue(all(r['execution_supported'] and r['requires_reviewed_publication'] and r['requires_independent_human_review'] for r in selected))
        self.assertIn('payload_sha256',next(r for r in selected if r['id']=='C16')['evidence_contracts']['self_assessment_submission']['regulatory_submission']['fields'])

def load_tests(loader,tests,pattern):
    suite=unittest.TestSuite(loader.loadTestsFromTestCase(CatalogueRuleTests))
    suite.addTests(CatalogueApiTests(name) for name in CatalogueApiTests.__dict__ if name.startswith('test_'))
    return suite
