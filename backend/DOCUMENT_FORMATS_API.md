# Additional evidence formats and local OCR

Implemented 14 December 2026. Migration `0033_evidence_extraction_metadata` records version-bound parser provenance; existing control contracts, source mappings and human decisions are unchanged.

## Accepted evidence

All existing single-file queued uploads, synchronous development uploads, bulk intake and collector members now support PDF, TXT, CSV, JSON, DOCX, XLSX, PNG, JPG and JPEG. The 5 MiB original-file limit remains. The Evidence vault's single-file and batch pickers advertise these extensions and show extraction methods/warnings in batch receipts. Legacy `.doc`, `.xls`, macro-enabled `.docm`/`.xlsm`, animated PNG and other image formats remain unsupported.

Malware scanning and release checks run before any new parser or OCR worker reads a document. Collector originals and children keep their parent-bundle checks. Originals are never converted in place or renamed. Existing authenticated workspace, scoped grant, download, quarantine, independent review, source integrity, retention and legal-review rules remain authoritative.

| Format | Citation locators | Interpretation |
| --- | --- | --- |
| DOCX | `paragraph:1`, `paragraph:2`, … | Paragraph order in the original main OOXML part, including table-cell paragraphs; not rendered Word page numbers |
| DOCX auxiliary parts | `part:header1:paragraph:1`, equivalent footer/footnote/endnote parts | Explicit source-part identity; no inferred pagination |
| XLSX | `sheet:1:cell:A1`, `sheet:1:cell:B2`, … | Original worksheet order/cell coordinate; sheet name and hidden-sheet status retained in metadata |
| Typed XLSX rows | `record:sheet:1:row:2` | Exact unique first-row field names including `kind`; compatible with existing CSV/JSON fact validation and mandatory confirmation |
| PNG/JPEG | `image:1` | Whole original image; OCR text is a proposal source, not verified evidence |
| PDF | `page:1`, `page:2`, … | Original PDF page number; native extraction retained, OCR fallback for pages with no extracted text |

DOCX text includes table-cell paragraphs, headers, footers and footnotes/endnotes. Embedded images are not OCR processed inside DOCX; they are flagged for visual review. An image-only DOCX with no extractable text is rejected: supply its PDF/image export for OCR. Tracked deletions are not promoted to current text and trigger a visual-review warning. This is text extraction, not a faithful Word layout renderer.

XLSX is opened read-only with external workbook links disabled. Cell formulas are **rejected**, including attempts to rely on cached results. Provide a separately verified values-only `.xlsx` when formulas are present. Macros, ActiveX, embedded executable/OLE objects and external workbook resources are rejected. External hyperlink text may be retained but links are never followed. No Office application is launched and no formula is evaluated. Worksheet styling, charts and images are not interpreted as facts. These boundaries follow the distinction between formulas and cached values documented by [openpyxl](https://openpyxl.readthedocs.io/en/stable/api/openpyxl.reader.excel.html).

## Local OCR configuration

The Python environment requires the pinned Pillow, pypdfium2 and openpyxl versions in `backend/requirements.txt`. Tesseract is an additional native executable with English language data. It was installed and real OCR tested on this development PC. Other worker hosts must install it separately.

The parser checks `DOCUMENT_OCR_EXECUTABLE`, otherwise Tesseract on PATH, otherwise the standard Windows `Program Files/Tesseract-OCR/tesseract.exe` location. For a custom installation:

```powershell
$env:DOCUMENT_OCR_EXECUTABLE = 'C:\Program Files\Tesseract-OCR\tesseract.exe'
```

Restart Django/workers after changing runtime configuration. OCR receives a bounded decoded image through stdin and returns local text/TSV through stdout. Nothing is uploaded to an external OCR or AI service. Scanned PDF pages are rendered locally using [pypdfium2](https://pypdfium2.readthedocs.io/en/stable/python_api.html). Native PDFs keep the existing extraction route and page locators.

OCR-derived text always returns `needs_page_review`, even when its word confidence is high. Mean word confidence is recorded as an OCR diagnostic, not a probability that a compliance assertion is correct. Confirm names, numbers, dates and layout against the original. A successfully processed but unreadable/blank image retains an empty image/page locator and requires visual review; it contributes no guessed text. Missing language/runtime dependencies, OCR execution failures and timeouts are retryable extraction failures and publish no successful blank exhibits.

Only image-only/empty-text PDF pages trigger OCR. A damaged, incomplete or misleading existing PDF text layer still requires human inspection; no completeness is inferred from extractable text. OCR currently uses English and does not guarantee handwriting, complex tables, rotation or multilingual recognition. Existing already-processed evidence versions are not silently rewritten: their original locators/confirmations remain intact. Submit a new evidence version for a newly extracted document rather than changing old citation text.

## Bounded processing

- Existing 5 MiB input and 5,000 exhibit limits remain; extracted text is capped at two million characters.
- New parsing runs in a short-lived isolated Python process with a 45-second wall timeout. Native PDF extraction keeps its existing 20-second limit before fallback. Worker leases include scanner deadline plus parsing/publication headroom.
- Office containers: at most 512 members, 25 MiB total expanded content, 10 MiB per member and 200:1 per-member compression ratio. Reject unsafe/duplicate paths, symlinks, encryption, unsupported compression, DTD/entities and oversized XML/attributes.
- XLSX: at most 20 worksheets, 5,000 source rows and 100 columns; actual cell coordinates are checked before streaming. Untrusted declared dimensions cannot expand a sparse workbook into an enormous scan.
- Images: at most 12 million decoded pixels and a single frame; declared type must match decoded PNG/JPEG. EXIF orientation is applied for OCR without altering the stored original.
- PDFs: at most 200 pages; rendered pages have the same pixel ceiling. OCR attempts at most ten image-only pages, with a 30-second shared soft budget and up to ten seconds per invocation. Remaining unprocessed pages retain explicit visual-review warnings and stable locators.
- POSIX workers also set process memory/CPU ceilings. Windows uses the input/archive/pixel/output/time bounds; these are not a hard operating-system memory sandbox. Production worker/container resource restrictions remain an operational deployment requirement.

## API and review provenance

No new upload route or alternate permission mechanism is introduced. Evidence detail includes `extraction` metadata, bound to the original evidence SHA-256: extractor version, per-locator method, warnings, OCR diagnostic confidence where available and `requires_human_review`. Bulk receipts expose a method/warning summary rather than full per-cell metadata. OCR-generated fact proposals add an explicit uncertainty note. Source scope, timestamp rules, enumerations, citations, current evidence versions and human fact confirmation continue through the existing validators.

Saved report snapshots include extraction provenance only for their selected exact evidence versions. Workspace exports include version-bound extraction metadata. Retention continues to delete original payloads and extracted exhibit text under existing policy/hold controls; method/locator metadata remains for audit traceability and never recreates purged bytes. Old reports and signatures are not rewritten. Existing confirmation, independent assessment review, Met and legal applicability decisions remain separate from parsing and OCR.

## Verification scope

Targeted tests cover real DOCX/XLSX extraction, paragraph/cell/row citations, typed fact proposals, real PNG/JPEG/scanned-PDF OCR, blank images, missing runtime/timeout failures, renamed files, formulas, macro/embedded/external resources, unsafe Office paths, decompression limits, sparse spreadsheet bounds, animated/oversized images, scanner-before-parser enforcement and collector reuse. Backend full-suite and combined manual acceptance testing remain deferred.

On 14 December 2026: 237 affected backend tests ran in 397.331 seconds, with 236 passed and one Unix-socket test skipped because this Windows Python has no `AF_UNIX`. The final focused run of 19 new format/collector regressions passed in 22.283 seconds with real local OCR enabled. Ten focused frontend browser tests and six API/configuration unit tests passed; TypeScript, production build, Django system checks and missing-migration checks passed. Browser tests use fictional API fixtures and are separate from the actual Tesseract/parser tests. Logs: `var/document-formats-targeted.log`, `var/document-formats-final.log`, `var/document-formats-browser.log`, `var/document-formats-frontend-build.log`.
