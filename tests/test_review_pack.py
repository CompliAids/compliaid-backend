"""Read-only source handoff, pending decisions and byte-integrity safeguards."""
import copy
import csv
import io
import json
import tempfile
import zipfile
from pathlib import Path
from django.test import TestCase
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.core.management import call_command
from django.core.management.base import CommandError
from backend import review_pack as rp, models, service, library
from backend.evidence import Invalid
from backend.management.commands.prepare_source_review import specimen

class ReviewPackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        manifest=json.loads((library.ROOT/'library/sources.json').read_text(encoding='utf-8-sig'))
        meta=next(m for m in manifest.values() if m.get('sha256')==rp.privacy_sources.P01)
        data=(library.ROOT/'library'/meta['file']).read_bytes()
        cls.edition=models.Edition.objects.create(hash=meta['sha256'],title=meta['title'],ids='P01',format='.pdf',quality='research_copy',original=data)
        models.Passage.objects.create(id=meta['sha256']+'/page:25',edition=cls.edition,page=25,locator='page:25',text='Unreviewed fixture transcription; does not assert legal approval.',quality='ocr_unreviewed')

    def test_collect_all_controls_requirements_and_no_customer_or_write_queries(self):
        with CaptureQueriesContext(connection) as queries: snapshot,files=rp.collect('2026-12-07')
        self.assertEqual({c['control'] for c in snapshot['controls']},{f'C{n:02}' for n in range(1,30)})
        self.assertEqual(len({(r['control'],r['requirement_key']) for r in snapshot['requirements']}),len(snapshot['requirements']))
        self.assertEqual(len(snapshot['requirements']),55)
        self.assertEqual({r['requirement_key'] for r in snapshot['requirements'] if r['control']=='C02'}, {'processing_records','retention_schedule','retention_disposal'})
        self.assertTrue(all(c['review']['status']=='pending' and c['review']['decision'] is None for c in snapshot['controls']+snapshot['requirements']))
        self.assertFalse(snapshot['customer_data_included'])
        for q in queries:
            sql=q['sql'].lower().lstrip()
            self.assertTrue(sql.startswith('select'),sql[:100])
            self.assertFalse(any(t in sql for t in ('backend_workspace','evidence','backend_account','auth_user')),sql[:100])
        self.assertTrue(all(name.endswith('.pdf') for name in files))
        self.assertTrue(snapshot['integrity_issues'])
        self.assertEqual(next(p for p in snapshot['passages'] if p['id'].endswith('/page:25') and p.get('edition_sha256')==self.edition.pk)['quality'],'ocr_unreviewed')
        self.assertEqual(snapshot['legal_review'],'pending')

    def test_original_integrity_failure_stops_generation(self):
        models.Edition.objects.filter(pk=self.edition.pk).update(original=b'corrupt')
        with self.assertRaisesRegex(Invalid,'byte-integrity'): rp.collect('2026-12-07')

    def test_bundle_hashes_originals_pending_returns_and_no_html(self):
        snapshot,files=rp.collect('2026-12-07')
        with tempfile.TemporaryDirectory() as tmp:
            result=rp.write_pack(snapshot,files,Path(tmp)/'review')
            with zipfile.ZipFile(result['zip']) as archive:
                manifest=json.loads(archive.read('manifest.json'))
                self.assertEqual(manifest['legal_review'],'pending')
                self.assertNotIn('manifest.json',{f['path'] for f in manifest['files']})
                self.assertEqual(set(archive.namelist()),{f['path'] for f in manifest['files']}|{'manifest.json'})
                for f in manifest['files']:
                    body=archive.read(f['path']); self.assertEqual(service.digest(body),f['sha256']); self.assertEqual(len(body),f['size'])
                for name in archive.namelist(): self.assertFalse(name.endswith('.html'))
                decisions=json.loads(archive.read('review-decisions.json'))
                self.assertEqual(decisions['legal_review'],'pending'); self.assertIsNone(decisions['reviewer'])
                self.assertEqual(len(decisions['control_reviews']),29)
                self.assertEqual(len(decisions['source_reviews']),len(snapshot['source_inventory']))
                self.assertTrue(all(r['review']['status']=='pending' and r['review']['amendment_scope'] is None for r in decisions['source_reviews']))
                for r in decisions['requirement_reviews']: self.assertIsNone(r['review']['reviewer']); self.assertIsNone(r['review']['decision'])
                rows=list(csv.DictReader(io.StringIO(archive.read('control-review.csv').decode('utf-8-sig'))))
                self.assertEqual(len(rows),29); self.assertTrue(all(r['status']=='pending' and r['reviewer']=='' for r in rows))

    def test_cannot_overwrite_existing_review_or_zip_or_escape_path(self):
        snapshot,files=rp.collect('2026-12-07')
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'review'; target.mkdir(); (target/'returned.txt').write_text('preserve')
            with self.assertRaises(Invalid): rp.write_pack(snapshot,{},target)
            self.assertEqual((target/'returned.txt').read_text(),'preserve')
            (Path(tmp)/'other.zip').write_bytes(b'original')
            with self.assertRaises(Invalid): rp.write_pack(snapshot,{},Path(tmp)/'other')
            self.assertFalse((Path(tmp)/'other').exists())
            for name in ('../escape.txt','C:\\escape.txt','C:escape.txt','sub\\escape.txt'):
                with self.assertRaises(Invalid): rp.write_pack(snapshot,{},Path(tmp)/'new',extra={name:b'data'})
            self.assertFalse((Path(tmp)/'escape.txt').exists())

    def test_csv_is_formula_safe_and_blank_means_unknown(self):
        rows=list(csv.DictReader(io.StringIO(rp.csv_bytes(['value','reviewer'],[dict(value='=1+1',reviewer=None),dict(value=' @SUM(A1)',reviewer=None)]).decode('utf-8-sig'))))
        self.assertEqual(rows[0]['value'],"'=1+1"); self.assertTrue(rows[1]['value'].startswith("'")); self.assertEqual(rows[0]['reviewer'],'')

    def test_legacy_keys_are_not_invented_api_keys(self):
        self.assertEqual(rp.keys('C08'),[None]); self.assertEqual(rp.keys('C06'),[None])
        self.assertEqual(set(rp.keys('C05')),{'transfer_map','transfer_basis'})
        self.assertEqual(set(rp.keys('C02')),{'processing_records','retention_schedule','retention_disposal'})
        self.assertTrue(all('/' in v for v in rp.source_roles('C14').values()))

    def test_fictional_diagnostic_has_no_human_approval_or_saved_run(self):
        files=specimen(); record=json.loads(files['specimens/fictional-rule-walkthrough.json'])
        self.assertIsNone(record['run_id']); self.assertIsNone(record['human_confirmation']); self.assertEqual(record['legal_review'],'pending')
        self.assertEqual(record['Met'],'not_assessed')
        self.assertEqual(record['complete_packet_findings'][-1]['status'],'evidenced')
        self.assertNotEqual(record['missing_onward_basis_findings'][-1]['status'],'evidenced')

    def test_management_snapshot_and_mismatched_brief_do_not_approve(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'snapshot.json'
            call_command('prepare_source_review',snapshot_only=out,as_of='2026-12-07',stdout=io.StringIO())
            self.assertEqual(json.loads(out.read_text())['legal_review'],'pending')
            with self.assertRaises(CommandError): call_command('prepare_source_review',snapshot_only=out,as_of='2026-12-07',stdout=io.StringIO())
            pdf=Path(tmp)/'brief.pdf'; pdf.write_bytes(b'%PDF-bad')
            pdf.with_suffix('.binding.json').write_text(json.dumps(dict(snapshot_sha256='0'*64,pdf_sha256='0'*64)))
            with self.assertRaises(CommandError): call_command('prepare_source_review',output=Path(tmp)/'bundle',brief=pdf,as_of='2026-12-07',stdout=io.StringIO())
            self.assertFalse((Path(tmp)/'bundle').exists())
        self.assertEqual(models.LibraryPublication.objects.count(),0)
