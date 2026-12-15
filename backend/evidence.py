"""Bounded intake for local evidence review. All extracted rows are untrusted text."""
import csv
import io
import json
import subprocess
import sys
import os
from datetime import date
from pathlib import Path

LIMIT = 5 * 1024 * 1024
ROW_LIMIT = 5000
EXTENSIONS = (".pdf", ".txt", ".csv", ".json", ".docx", ".xlsx", ".png", ".jpg", ".jpeg")


class ExtractionRows(list):
    def __init__(self, rows, metadata):
        super().__init__(rows)
        self.metadata = metadata


def store_extraction(version, rows):
    metadata = getattr(rows, "metadata", None)
    if metadata:
        from . import models
        models.EvidenceExtraction.objects.update_or_create(evidence=version,
            defaults=dict(sha256=version.digest, metadata=metadata))

    from .content_risk import evidence_observation
    evidence_observation(version,rows)


def document_extract(suffix, data):
    from django.conf import settings
    environment = dict(os.environ, COMPLIAID_OCR_EXECUTABLE=getattr(settings, "DOCUMENT_OCR_EXECUTABLE", ""))
    try:
        result = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("document_rows.py")), suffix],
            input=data, capture_output=True, timeout=45, env=environment, check=False)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ExtractionUnavailable("Document extraction is temporarily unavailable or timed out") from exc
    if len(result.stdout) > 12*1024*1024:
        raise Invalid("Extracted output exceeds intake limits")
    try:
        value = json.loads(result.stdout)
        if isinstance(value,dict) and "unavailable" in value:
            raise ExtractionUnavailable("Document parser or local OCR runtime is temporarily unavailable")
        if result.returncode or "error" in value:
            # Parser-specific exceptions may contain document text; return only a safe category.
            raise Invalid("Document rejected: damaged, encrypted, active-content or outside extraction limits. Formulas require a verified values-only workbook.")
        rows = value["rows"]
        if value["status"] not in ("ready_for_review", "needs_page_review") or not 0 < len(rows) <= ROW_LIMIT:
            raise ValueError()
        if any(not isinstance(r, list) or len(r) != 2 or not all(isinstance(v, str) for v in r) for r in rows):
            raise ValueError()
        if len({string(r[0], "locator") for r in rows}) != len(rows) or sum(len(r[1]) for r in rows) > 2_000_000:
            raise ValueError()
        return value["status"], ExtractionRows([(loc, text) for loc, text in rows], value["metadata"])
    except (KeyError, TypeError, json.JSONDecodeError, RecursionError) as exc:
        raise Invalid("Document extraction returned invalid output") from exc


class Invalid(ValueError):
    pass


class ExtractionUnavailable(RuntimeError):
    """Transient process startup/timeout failure, distinct from an invalid document."""


def string(value, field, limit=300):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise Invalid(f"Invalid {field}")
    return value.strip()


def iso_day(value):
    try:
        parsed = date.fromisoformat(string(value, "date"))
    except ValueError as exc:
        raise Invalid("Use an ISO date (YYYY-MM-DD)") from exc
    if parsed.isoformat() != value:
        raise Invalid("Use an ISO date (YYYY-MM-DD)")
    return value


def extract(name, data, case):
    suffix = Path(name).suffix.lower()
    if suffix in (".docx", ".xlsx", ".png", ".jpg", ".jpeg"):
        return document_extract(suffix, data)
    if suffix == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise Invalid("Invalid PDF header")
        try:
            result = subprocess.run([sys.executable, "-I", str(Path(__file__).with_name("pdf_rows.py"))],
                                    input=data, capture_output=True, timeout=20, check=True)
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise ExtractionUnavailable("PDF extraction is temporarily unavailable or timed out") from exc
        except subprocess.SubprocessError as exc:
            raise Invalid("PDF extraction failed; check installation, encryption, damage and size") from exc
        pages = json.loads(result.stdout)
        if not all(pages):
            return document_extract(".pdf", data)
        status = "ready_for_review" if all(pages) else "needs_page_review"
        return status, ExtractionRows([(f"page:{i}", line) for i, line in enumerate(pages, 1)],
            dict(version="document-intake/2", locators={f"page:{i}":dict(method="pdf_text") for i in range(1,len(pages)+1)}, warnings=[], requires_human_review=True))
    if suffix not in (".txt", ".json", ".csv"):
        raise Invalid("Accepted file types: PDF, UTF-8 TXT/JSON/CSV, DOCX, XLSX, PNG and JPEG")
    try:
        content = data.decode("utf-8-sig")
        if "\0" in content:
            raise Invalid("Unexpected binary content")
        if suffix == ".txt":
            rows = [(f"line:{n}", line) for n, line in enumerate(content.splitlines(), 1) if line.strip()]
        elif suffix == ".csv":
            reader = csv.reader(io.StringIO(content, newline=""), strict=True)
            header = next(reader, None)
            if not header or any(not k.strip() for k in header) or len(set(header)) != len(header):
                raise Invalid("CSV needs unique named columns")
            rows = []
            for n, values in enumerate(reader, 2):
                if len(values) != len(header):
                    raise Invalid(f"Invalid column count at record {n}")
                rows.append((f"record:{n}", json.dumps(dict(zip(header, values)), ensure_ascii=False)))
        else:
            doc = json.loads(content)
            if isinstance(doc, dict) and "exhibits" in doc:
                for key in ("entity", "application", "assessment_period"):
                    if doc.get(key) != case[key]:
                        raise Invalid(f"Packet {key} differs from the assessment")
                if doc.get("rule_id") != case["control"]:
                    raise Invalid("Packet control differs from the assessment")
                rows = [(r["locator"], json.dumps({"type": e["document_type"], "origin": e["origin"],
                         "text": r["text"]}, ensure_ascii=False)) for e in doc["exhibits"] for r in e["rows"]]
            elif isinstance(doc, list):
                rows = [(f"record:{i}", json.dumps(r, ensure_ascii=False)) for i, r in enumerate(doc, 1)]
            else:
                raise Invalid("Use an array of records or an evidence packet with exhibits")
    except (UnicodeError, csv.Error, KeyError, TypeError, json.JSONDecodeError, RecursionError) as exc:
        raise Invalid("File could not be parsed as the declared format") from exc
    if not 0 < len(rows) <= ROW_LIMIT:
        raise Invalid(f"Expected 1 to {ROW_LIMIT} non-empty records")
    if len({string(loc, "locator") for loc, _ in rows}) != len(rows):
        raise Invalid("Duplicate locator")
    return "ready_for_review", rows

