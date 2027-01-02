"""Real isolated extraction and hostile-format rejection; no model inference."""
import io
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import patch
import unittest
import zipfile

from django.test import TestCase, override_settings
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont

from backend import evidence, jobs, models, private_storage, service, record_coverage
from .test_audit_cycles import CycleFixture


def office(parts):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,body in parts.items(): archive.writestr(name,body)
    return out.getvalue()


def docx(text="Fictional policy: user access is reviewed quarterly."):
    from xml.sax.saxutils import escape
    return office({"[Content_Types].xml":'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "word/document.xml":f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Reviewer: Ada</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>'})


def xlsx(values):
    out=io.BytesIO();book=Workbook();sheet=book.active;sheet.title="Fictional roster"
    for row in values: sheet.append(row)
    book.save(out);book.close();return out.getvalue()


def picture(kind="PNG", text="ACCESS REVIEW COMPLETE"):
    image=Image.new("RGB",(1100,220),"white")
    try: font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",44)
    except OSError:
        try: font=ImageFont.truetype("DejaVuSans.ttf",44)
        except OSError: font=ImageFont.load_default(size=44)
    ImageDraw.Draw(image).text((30,65),text,fill="black",font=font)
    out=io.BytesIO();image.save(out,format=kind);image.close();return out.getvalue()


OCR=bool(shutil.which("tesseract") or Path("C:/Program Files/Tesseract-OCR/tesseract.exe").is_file())


class DocumentFormatTests(TestCase):
    def test_docx_paragraph_and_table_text_have_stable_locators(self):
        state,rows=evidence.extract("policy.docx",docx(),{})
        self.assertEqual(state,"ready_for_review")
        self.assertIn(("paragraph:2","Reviewer: Ada"),rows)
        self.assertEqual(rows.metadata["locators"]["paragraph:1"]["method"],"docx_text")
        self.assertEqual(evidence.extract("policy.docx",docx(),{})[1],rows)

    def test_xlsx_cells_and_typed_rows_preserve_source_identity(self):
        state,rows=evidence.extract("roster.xlsx",xlsx([["kind","account","pair_count"],["grant","ABC",1]]),{})
        self.assertEqual(state,"ready_for_review")
        self.assertIn(("sheet:1:cell:B2","ABC"),rows)
        record=json.loads(dict(rows)["record:sheet:1:row:2"])
        self.assertEqual(record,dict(kind="grant",account="ABC",pair_count=1))
        self.assertEqual(rows.metadata["locators"]["sheet:1:cell:A1"]["sheet"],"Fictional roster")

    def test_formulas_are_not_evaluated_or_imported_as_cached_facts(self):
        with self.assertRaises(evidence.Invalid): evidence.extract("formula.xlsx",xlsx([["Value"],["=1+1"]]),{})

    def test_huge_sparse_cell_coordinate_is_rejected_before_row_expansion(self):
        book=Workbook();book.active["XFD1048576"]="Unexpected";out=io.BytesIO();book.save(out);book.close()
        with self.assertRaises(evidence.Invalid): evidence.extract("sparse.xlsx",out.getvalue(),{})

    def test_unsafe_office_packages_and_entities_are_rejected(self):
        base={"[Content_Types].xml":"<Types/>","word/document.xml":"<document/>"}
        variants=[{"../outside.xml":"<x/>"},{"word/vbaProject.bin":b"macro"},
            {"word/document.xml":'<!DOCTYPE x [<!ENTITY a "bad">]><x>&a;</x>'},
            {"word/_rels/document.xml.rels":'<Relationships><Relationship Type="image" TargetMode="External" Target="https://example.test/private"/></Relationships>'},
            {"word/document.xml":'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:instrText>DDEAUTO external</w:instrText></w:document>'},
            {"word/bomb.xml":"<x>"+"a"*200000+"</x>"}]
        for extra in variants:
            with self.subTest(parts=list(extra)),self.assertRaises(evidence.Invalid):
                evidence.extract("unsafe.docx",office({**base,**extra}),{})

    def test_external_workbook_connections_are_rejected(self):
        raw=xlsx([["Account"],["Fictional"]])
        with zipfile.ZipFile(io.BytesIO(raw)) as original:
            parts={name:original.read(name) for name in original.namelist()}
        parts["xl/connections.xml"]="<connections/>"
        with self.assertRaises(evidence.Invalid): evidence.extract("connected.xlsx",office(parts),{})

    def test_renamed_invalid_files_and_macro_extensions_are_rejected(self):
        for name,raw in (("renamed.docx",b"not a zip"),("renamed.xlsx",docx()),("renamed.png",docx()),("macro.docm",docx())):
            with self.subTest(name=name),self.assertRaises(evidence.Invalid): evidence.extract(name,raw,{})

    def test_animated_png_and_oversized_images_are_rejected(self):
        first=Image.new("RGB",(10,10),"red");second=Image.new("RGB",(10,10),"blue");out=io.BytesIO()
        first.save(out,format="PNG",save_all=True,append_images=[second]);first.close();second.close()
        with self.assertRaises(evidence.Invalid): evidence.extract("animated.png",out.getvalue(),{})
        large=Image.new("1",(4000,3100),1);out=io.BytesIO();large.save(out,format="PNG");large.close()
        with self.assertRaises(evidence.Invalid): evidence.extract("large.png",out.getvalue(),{})

    @override_settings(DOCUMENT_OCR_EXECUTABLE="definitely-not-an-installed-ocr-engine")
    def test_missing_ocr_is_retryable_and_never_publishes_blank_success(self):
        with self.assertRaises(evidence.ExtractionUnavailable): evidence.extract("scan.png",picture(),{})

    @unittest.skipUnless(OCR,"Tesseract is an external runtime dependency")
    def test_actual_png_and_jpeg_ocr_remain_human_review_evidence(self):
        for suffix,kind in (("png","PNG"),("jpg","JPEG"),("jpeg","JPEG")):
            with self.subTest(suffix=suffix):
                state,rows=evidence.extract("scan."+suffix,picture(kind),{})
                self.assertEqual(state,"needs_page_review")
                self.assertIn("ACCESS REVIEW",rows[0][1])
                metadata=rows.metadata["locators"]["image:1"]
                self.assertEqual(metadata["method"],"tesseract_ocr")
                self.assertIn("inspect the original",metadata["warning"])

    @unittest.skipUnless(OCR,"Tesseract is an external runtime dependency")
    def test_actual_scanned_pdf_ocr_keeps_pdf_page_citation(self):
        state,rows=evidence.extract("scanned.pdf",picture("PDF"),{})
        self.assertEqual(state,"needs_page_review")
        self.assertEqual(rows[0][0],"page:1")
        self.assertIn("ACCESS REVIEW",rows[0][1])
        self.assertEqual(rows.metadata["locators"]["page:1"]["method"],"tesseract_ocr")

    def test_isolated_worker_timeout_is_retryable_instead_of_bad_document(self):
        with patch("backend.evidence.subprocess.run",side_effect=subprocess.TimeoutExpired("parser",45)):
            with self.assertRaises(evidence.ExtractionUnavailable): evidence.extract("policy.docx",docx(),{})

    @unittest.skipUnless(OCR,"Tesseract is an external runtime dependency")
    def test_blank_image_has_no_guessed_text_and_requires_visual_review(self):
        out=io.BytesIO();image=Image.new("RGB",(300,200),"white");image.save(out,format="PNG");image.close()
        state,rows=evidence.extract("blank.png",out.getvalue(),{})
        self.assertEqual(state,"needs_page_review")
        self.assertEqual(rows,[("image:1","")])


@override_settings(LOCAL_DEV=False)
class DocumentFormatAPITests(CycleFixture,TestCase):
    def setUp(self):
        super().setUp();self.case=self.assessment(self.workspace)

    def upload(self,name,raw):
        return self.api(f"/v1/assessments/{self.case.pk}/evidence/jobs?filename={name}",raw,"POST",client=self.cc,status=202)

    def test_queue_scans_before_parsing_and_publishes_version_bound_provenance(self):
        raw=docx();job=self.upload("policy.docx",raw)
        with patch("backend.jobs.extract",wraps=evidence.extract) as parse:
            self.assertEqual(jobs.perform_one("formats-test",self.workspace.pk),"succeeded")
            parse.assert_called_once()
        version=models.Evidence.objects.get(pk=job["input"]["evidence_id"])
        self.assertEqual(private_storage.evidence_bytes(version,str(self.workspace.pk)),raw)
        detail=self.api(f"/v1/assessments/{self.case.pk}/evidence/{version.pk}")
        self.assertEqual(detail["extraction"]["version"],"document-intake/2")
        self.assertTrue(any(r["locator"]=="paragraph:1" for r in detail["rows"]))
        self.assertEqual(version.extraction.sha256,version.digest)
        self.assertFalse(models.Confirmation.objects.exists())
        coverage,*_=record_coverage.build(str(self.workspace.pk),[],[],[],{version.pk})
        self.assertEqual(coverage["extraction_records"][0]["sha256"],version.digest)

    def test_quarantine_blocks_new_format_extraction(self):
        self.upload("policy.docx",docx())
        with patch("backend.private_storage.ensure_available",side_effect=service.Conflict("Fictional hold")),patch("backend.jobs.extract") as parse:
            jobs.perform_one("formats-test",self.workspace.pk)
            parse.assert_not_called()
        self.assertFalse(models.EvidenceExtraction.objects.exists())

    def test_xlsx_typed_fact_proposals_keep_exact_sheet_row_citations(self):
        row=["licence",self.case.entity,self.case.application,self.case.environment,"2026-06-20T09:00:00+01:00","payment service bank"]
        raw=xlsx([["kind","entity","application","environment","at","class"],row])
        job=self.upload("licence.xlsx",raw);self.assertEqual(jobs.perform_one("formats-test",self.workspace.pk),"succeeded")
        candidates=self.api(f"/v1/assessments/{self.case.pk}/facts/candidates")
        self.assertTrue(any(f["kind"]=="licence" and f["locator"]=="record:sheet:1:row:2" and f["version"]==job["input"]["evidence_id"] for f in candidates["facts"]))
        self.assertFalse(models.Confirmation.objects.exists())

    def test_bulk_manifest_accepts_additional_extensions(self):
        items=[]
        for index,name in enumerate(("policy.docx","roster.xlsx","scan.png","scan.jpg","scan.jpeg")):
            items.append(dict(client_ref=str(index),assessment_id=self.case.pk,filename=name,sha256="a"*64,size=100,
                control_id="C08",period_start=self.case.start,period_end=self.case.end))
        result=self.api("/v1/evidence-intakes",dict(title="Additional formats",items=items),"POST",client=self.cc,key="formats")
        self.assertEqual(result["counts"],{"waiting_upload":5})

    @override_settings(DOCUMENT_OCR_EXECUTABLE="definitely-not-an-installed-ocr-engine")
    def test_missing_ocr_job_retries_without_publishing_exhibits_or_metadata(self):
        job=self.upload("image.png",picture())
        self.assertEqual(jobs.perform_one("formats-test",self.workspace.pk),"retry_wait")
        saved=models.BackgroundJob.objects.get(pk=job["id"])
        self.assertEqual(saved.error_code,"extractor_unavailable")
        self.assertFalse(models.Exhibit.objects.filter(version_id=job["input"]["evidence_id"]).exists())
        self.assertFalse(models.EvidenceExtraction.objects.exists())
