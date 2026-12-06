"""Bounded intake for local evidence review. All extracted rows are untrusted text."""
import csv
import io
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

LIMIT = 5 * 1024 * 1024
ROW_LIMIT = 5000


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
        status = "ready_for_review" if all(pages) else "needs_page_review"
        return status, [(f"page:{i}", line) for i, line in enumerate(pages, 1)]
    if suffix not in (".txt", ".json", ".csv"):
        raise Invalid("Accepted file types: PDF, UTF-8 text, JSON and CSV")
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

