"""Source-fidelity and pending-decision checks, not tests of legal interpretation."""
import copy
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.test import TestCase
from django.core.management import call_command
from django.core.management.base import CommandError
from pypdf import PdfReader
from backend import models,review_pack as rp,lawyer_review as lr
from . import test_catalogue_controls as catalogue_tests

class LawyerReviewTests(catalogue_tests.CatalogueApiTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        readers={}
        for c in lr.CARDS.values():
            for code,loc,anchor,words,label in c['refs']:
                if code=='visual': continue
                sha=lr.cc.EDITIONS[code]
                pid=sha+('/web' if loc=='web' else '/page:'+str(loc) if isinstance(loc,int) else '/'+loc)
                if models.Passage.objects.filter(pk=pid).exists(): continue
                if not isinstance(loc,int): raise AssertionError('Missing fixture provision '+pid)
                edition=models.Edition.objects.get(pk=sha)
                if sha not in readers: readers[sha]=PdfReader(io.BytesIO(bytes(edition.original)))
                body=readers[sha].pages[loc-1].extract_text()
                models.Passage.objects.create(id=pid,edition=edition,page=loc,locator='page:'+str(loc),text=body,quality='extracted')

    def material(self): return lr.assemble(rp.collect('2026-12-07')[0])

    def test_all_29_controls_have_clauses_checks_proposed_scope_and_questions(self):
        material=self.material()
        self.assertEqual({c['control'] for c in material['controls']},{f'C{n:02}' for n in range(1,30)})
        for c in material['controls']:
            self.assertEqual(c['legal_review'],'pending'); self.assertIsNone(c['reviewer']); self.assertIsNone(c['legal_decision'])
            for key in ('source_clauses','proposed_applicability','proposed_reading','backend_checks','specific_questions'): self.assertTrue(c[key])
        self.assertEqual(sum(len(c['requirement_keys']) for c in material['controls']),55)
        self.assertEqual(len(material['source_page_exhibits']),3)

    def test_indexed_excerpts_match_exact_normalised_source_spans(self):
        for c in self.material()['controls']:
            for q in c['source_clauses']:
                self.assertEqual(q['edition_sha256'],q['source_record']['edition_sha256'])
                if q['extraction_method']!='indexed_text_excerpt': continue
                self.assertEqual(q['excerpt'],q['normalised_page_text'][q['normalised_start']:q['normalised_end']].rstrip())
                self.assertTrue(q['source_record']['retrievals'])
                self.assertGreater(len(q['excerpt']),10)

    def test_held_transcriptions_are_candidates_and_do_not_rewrite_index(self):
        before=list(models.Passage.objects.order_by('id').values_list('id','quality','text'))
        material=self.material()
        visual=[q for c in material['controls'] for q in c['source_clauses'] if q['extraction_method'].startswith('visual')]
        self.assertEqual({q['source_id'] for q in visual},{'B06','S02','L02'})
        self.assertTrue(all(q['source_quality']=='held' and q.get('annex') for q in visual))
        self.assertEqual(before,list(models.Passage.objects.order_by('id').values_list('id','quality','text')))
        self.assertEqual(models.LibraryPublication.objects.count(),0)

    def test_key_scope_questions_and_excerpt_boundaries_are_explicit(self):
        rows={c['control']:c for c in self.material()['controls']}
        self.assertIn('February 28',rows['C16']['proposed_reading'])
        self.assertIn('anti-malware',rows['C18']['specific_questions'][1])
        self.assertIn('76(i)',rows['C20']['proposed_reading'])
        self.assertNotIn('(e)',rows['C02']['source_clauses'][0]['excerpt'])
        self.assertNotIn('30.',rows['C04']['source_clauses'][1]['excerpt'])
        self.assertNotIn('multifactor',rows['C08']['source_clauses'][1]['excerpt'])
        self.assertNotIn('Resources',rows['C27']['source_clauses'][1]['excerpt'])

    def test_bad_quote_anchor_fails_instead_of_quoting_unrelated_text(self):
        snapshot=rp.collect('2026-12-07')[0]; c=copy.deepcopy(lr.CARDS['C02'])
        old=c['refs'][0]; c['refs'][0]=(old[0],old[1],'THIS ANCHOR DOES NOT EXIST',old[3],old[4])
        with patch.dict(lr.CARDS,{'C02':c}):
            with self.assertRaisesRegex(ValueError,'anchor not found'): lr.assemble(snapshot)

    def test_command_creates_pending_substantive_snapshot_and_rejects_stale_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'snapshot.json'
            call_command('prepare_source_review',snapshot_only=path,as_of='2026-12-07',lawyer_content=True,stdout=io.StringIO())
            snapshot=json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(len(snapshot['lawyer_review']['controls']),29); self.assertEqual(len(snapshot['requirements']),55)
            self.assertEqual(snapshot['lawyer_review']['legal_review'],'pending')
            pdf=Path(tmp)/'wrong.pdf'; pdf.write_bytes(b'%PDF-stale')
            pdf.with_suffix('.binding.json').write_text(json.dumps(dict(snapshot_sha256='0'*64,pdf_sha256='0'*64,legal_review='pending')))
            with self.assertRaises(CommandError): call_command('prepare_source_review',output=Path(tmp)/'pack',as_of='2026-12-07',lawyer_content=True,lawyer_document=pdf,stdout=io.StringIO())
            self.assertFalse((Path(tmp)/'pack').exists())
