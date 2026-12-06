"""Short-lived PDF text extraction process used by the local evidence API."""
import io
import json
import sys
from pypdf import PdfReader

if __name__ == "__main__":
    pdf = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if pdf.is_encrypted or not 0 < len(pdf.pages) <= 200:
        raise ValueError("Encrypted or oversized PDF")
    rows = []
    total = 0
    for page in pdf.pages:
        text = (page.extract_text() or "").strip()
        total += len(text)
        if total > 2_000_000:
            raise ValueError("Extracted text exceeds local intake limit")
        rows.append(text)
    sys.stdout.buffer.write(json.dumps(rows).encode("utf-8"))

