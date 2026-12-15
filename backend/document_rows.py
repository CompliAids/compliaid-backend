"""Short-lived bounded OOXML/image/OCR parser. No network or application execution."""
import csv
import io
import json
import os
import re
from pathlib import PurePosixPath, Path
import shutil
import stat
import subprocess
import sys
import time
import warnings
import xml.etree.ElementTree as ET
import zipfile

MAX_TEXT = 2_000_000
MAX_ROWS = 5000
MAX_PIXELS = 12_000_000
VERSION = "document-intake/2"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class OCRUnavailable(RuntimeError):
    pass


class Parser:
    def __init__(self):
        self.rows, self.methods, self.warnings = [], {}, []
        self.total = 0
        self.deadline = time.monotonic()+30

    def add(self, loc, text, method, **metadata):
        if not 0 < len(loc) <= 300 or len(self.rows) >= MAX_ROWS or self.total+len(text) > MAX_TEXT:
            raise ValueError("Extracted rows/text exceed intake limits")
        self.total += len(text)
        self.rows.append([loc, text])
        self.methods[loc] = dict(method=method, **metadata)

    def package(self, data, kind):
        archive = zipfile.ZipFile(io.BytesIO(data))
        entries = archive.infolist()
        if not 1 <= len(entries) <= 512 or sum(e.file_size for e in entries) > 25*1024*1024:
            raise ValueError("Office archive expanded-size/member limit exceeded")
        seen = set()
        for e in entries:
            path = PurePosixPath(e.filename)
            name = e.filename.casefold()
            mode = stat.S_IFMT(e.external_attr >> 16)
            if (len(name)>300 or name in seen or path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                    or mode not in (0, stat.S_IFREG, stat.S_IFDIR) or e.flag_bits & 1
                    or e.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or e.file_size > 10*1024*1024 or e.file_size > max(1, e.compress_size)*200):
                raise ValueError("Unsafe, encrypted or oversized Office archive member")
            if any(v in name for v in ("vbaproject", "activex/", "embeddings/", "externallinks/", "querytables/")) or name=="xl/connections.xml":
                raise ValueError("Macros, embedded objects and external workbook links are unsupported")
            seen.add(name)
        required = "word/document.xml" if kind == ".docx" else "xl/workbook.xml"
        if required not in archive.namelist() or "[Content_Types].xml" not in archive.namelist():
            raise ValueError("Office package does not match the declared format")
        for e in entries:
            raw = archive.read(e)
            if not e.filename.lower().endswith((".xml", ".rels")) and not raw.lstrip().startswith((b"<", b"\xef\xbb\xbf<", b"\xff\xfe", b"\xfe\xff")):
                continue
            if b"\0" in raw or b"<!doctype" in raw.lower() or b"<!entity" in raw.lower():
                raise ValueError("DTD/entities and non-UTF-8 Office XML are unsupported")
            node = ET.fromstring(raw)
            if sum(1 for _ in node.iter()) > 50000:
                raise ValueError("Office XML element limit exceeded")
            if any(len(value)>2000 for element in node.iter() for value in element.attrib.values()):
                raise ValueError("Office XML attribute limit exceeded")
            if any(len(sheet.attrib.get("name",""))>200 for sheet in node.iter(S+"sheet")):
                raise ValueError("Workbook sheet name limit exceeded")
            for cell in node.iter(S+"c"):
                match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,3})", cell.attrib.get("r", ""))
                column = 0
                if match:
                    for letter in match[1]: column = column*26+ord(letter)-64
                if not match or column > 100 or int(match[2]) > 5000:
                    raise ValueError("Workbook cell coordinate limit exceeded")
            if node.find(".//"+S+"f") is not None:
                raise ValueError("Formula cells are unsupported; provide an independently verified values-only workbook")
            if any("macroenabled" in n.attrib.get("ContentType", "").lower() for n in node.iter()):
                raise ValueError("Macro-enabled Office content is unsupported")
            for rel in node.iter():
                instruction = rel.text or "" if rel.tag==W+"instrText" else rel.attrib.get(W+"instr", "")
                if re.search(r"\b(?:DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|LINK)\b", instruction, re.I):
                    raise ValueError("Dynamic external Office fields are unsupported")
                if rel.attrib.get("TargetMode", "").casefold() == "external":
                    if not rel.attrib.get("Type", "").endswith("/hyperlink"):
                        raise ValueError("External Office resources are unsupported")
                    if "External hyperlinks were not followed" not in self.warnings:
                        self.warnings.append("External hyperlinks were not followed")
        return archive

    def docx(self, data):
        with self.package(data, ".docx") as archive:
            parts = ["word/document.xml"] + sorted(n for n in archive.namelist() if
                n.startswith(("word/header", "word/footer")) and n.endswith(".xml"))
            parts += [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in archive.namelist()]
            for part in parts:
                root = ET.fromstring(archive.read(part))
                prefix = "" if part == "word/document.xml" else "part:"+Path(part).stem+":"
                number = 0
                for p in root.iter(W+"p"):
                    number += 1
                    text = "".join((n.text or "") if n.tag == W+"t" else "\n" if n.tag == W+"br" else "\t" if n.tag == W+"tab" else "" for n in p.iter())
                    if text.strip(): self.add(prefix+f"paragraph:{number}", text, "docx_text", part=part)
                if root.find(".//"+W+"drawing") is not None:
                    self.warnings.append("Embedded document images require visual review; DOCX image OCR is not performed")
                if root.find(".//"+W+"del") is not None:
                    self.warnings.append("Tracked changes require visual review; deleted text is not treated as current text")

    def xlsx(self, data):
        # Preflight every package member before openpyxl is allowed to read it.
        with self.package(data, ".xlsx") as archive:
            for name in archive.namelist():
                if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                    root = ET.fromstring(archive.read(name))
                    if root.find(".//"+S+"f") is not None:
                        raise ValueError("Formula cells are unsupported; provide an independently verified values-only workbook")
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
        try:
            if not 1 <= len(book.worksheets) <= 20: raise ValueError("Workbook sheet limit exceeded")
            for number, sheet in enumerate(book.worksheets, 1):
                # Ignore untrusted declared dimensions; bound actual streamed cells.
                sheet.reset_dimensions()
                headers = None
                for r, cells in enumerate(sheet.iter_rows(), 1):
                    if r > 5000 or len(cells) > 100: raise ValueError("Workbook row/column limit exceeded")
                    values = []
                    for cell in cells:
                        if cell.data_type == "f": raise ValueError("Formula cells are unsupported")
                        value = cell.value
                        if hasattr(value, "isoformat"): value = value.isoformat()
                        values.append(value)
                        if value is not None:
                            self.add(f"sheet:{number}:cell:{cell.coordinate}", str(value), "xlsx_cell", sheet=sheet.title,
                                hidden_sheet=sheet.sheet_state != "visible")
                    if r == 1:
                        names = [str(v).strip() if v is not None else "" for v in values]
                        if names and all(names) and len(set(names)) == len(names) and "kind" in names:
                            headers = names
                    elif headers and len(values) == len(headers) and any(v is not None for v in values):
                        row = dict(zip(headers, values))
                        self.add(f"record:sheet:{number}:row:{r}", json.dumps(row, ensure_ascii=False), "xlsx_record", sheet=sheet.title,
                            note="Typed row uses the exact first-row column names; human confirmation remains required")
        finally: book.close()

    def ocr(self, image):
        executable = os.environ.get("COMPLIAID_OCR_EXECUTABLE") or shutil.which("tesseract")
        if not executable and os.name == "nt":
            candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files"))/"Tesseract-OCR/tesseract.exe"
            if candidate.is_file(): executable = str(candidate)
        if not executable:
            raise OCRUnavailable("Local OCR runtime is not installed/configured")
        remaining = self.deadline-time.monotonic()
        if remaining <= 1:
            return "", dict(method="ocr_budget_exceeded", warning="OCR budget exhausted; visually review this page")
        output = io.BytesIO(); image.convert("RGB").save(output, format="PNG")
        try:
            result = subprocess.run([executable, "stdin", "stdout", "-l", "eng", "--psm", "6", "tsv"],
                input=output.getvalue(), capture_output=True, timeout=min(10, remaining), check=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except (OSError, subprocess.SubprocessError):
            raise OCRUnavailable("Local OCR failed or timed out") from None
        if len(result.stdout) > 8*1024*1024: raise ValueError("OCR output limit exceeded")
        lines, scores = {}, []
        for index, word in enumerate(csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t")):
            if index > 20000: raise ValueError("OCR word limit exceeded")
            if word.get("text", "").strip():
                key = tuple(word.get(k) for k in ("block_num", "par_num", "line_num"))
                lines.setdefault(key, []).append(word["text"])
                confidence = float(word["conf"])
                if confidence >= 0: scores.append(confidence)
        return "\n".join(" ".join(words) for words in lines.values()), dict(method="tesseract_ocr",
            mean_word_confidence=round(sum(scores)/len(scores), 2) if scores else None,
            warning="OCR may misread names, numbers and layout; inspect the original before confirming facts")

    def image(self, data, suffix):
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                expected = "PNG" if suffix == ".png" else "JPEG"
                if image.format != expected or getattr(image, "n_frames", 1) != 1 or image.width*image.height > MAX_PIXELS:
                    raise ValueError("Image format, frame or pixel limit exceeded")
                image.load()
                text, method = self.ocr(ImageOps.exif_transpose(image))
                self.add("image:1", text, **method)

    def pdf(self, data):
        from pypdf import PdfReader
        import pypdfium2 as pdfium
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted or not 0 < len(pdf.pages) <= 200: raise ValueError("Encrypted or oversized PDF")
        rendered = None
        attempts = 0
        try:
            for n, page in enumerate(pdf.pages, 1):
                text = (page.extract_text() or "").strip()
                method = dict(method="pdf_text")
                if not text:
                    if attempts >= 10:
                        method = dict(method="ocr_page_limit", warning="At most ten image-only pages are OCR processed; visually review this page")
                    else:
                        attempts += 1
                        if rendered is None: rendered = pdfium.PdfDocument(data)
                        p = rendered[n-1]
                        try:
                            width, height = p.get_size()
                            if width <= 0 or height <= 0 or width*height*4 > MAX_PIXELS:
                                raise ValueError("Rendered PDF page pixel limit exceeded")
                            bitmap = p.render(scale=2, may_draw_forms=False)
                            try: text, method = self.ocr(bitmap.to_pil())
                            finally: bitmap.close()
                        finally: p.close()
                self.add(f"page:{n}", text, **method)
        finally:
            if rendered is not None: rendered.close()

    def result(self):
        if not self.rows: raise ValueError("No extractable document text")
        uncertain = bool(self.warnings) or any(not text.strip() or self.methods[loc]["method"] not in
            ("docx_text", "xlsx_cell", "xlsx_record", "pdf_text") for loc, text in self.rows)
        return dict(status="needs_page_review" if uncertain else "ready_for_review", rows=self.rows,
            metadata=dict(version=VERSION, locators=self.methods, warnings=list(dict.fromkeys(self.warnings+
                [v["warning"] for v in self.methods.values() if v.get("warning")])), requires_human_review=True))


if __name__ == "__main__":
    # POSIX deployments also get a process memory/CPU ceiling; Windows still has
    # strict archive, pixel, row, output and parent-process wall-clock limits.
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (768*1024*1024, 768*1024*1024))
        resource.setrlimit(resource.RLIMIT_CPU, (40, 40))
    try:
        data = sys.stdin.buffer.read(5*1024*1024+1)
        if not 0 < len(data) <= 5*1024*1024: raise ValueError("Input size limit exceeded")
        parser = Parser()
        suffix = sys.argv[1]
        if suffix == ".docx": parser.docx(data)
        elif suffix == ".xlsx": parser.xlsx(data)
        elif suffix == ".pdf": parser.pdf(data)
        else: parser.image(data, suffix)
        sys.stdout.buffer.write(json.dumps(parser.result(), ensure_ascii=False).encode("utf-8"))
    except (OCRUnavailable, ImportError):
        sys.stdout.buffer.write(json.dumps(dict(unavailable="Document parser or local OCR runtime unavailable")).encode("utf-8"))
        sys.exit(3)
    except Exception as exc:
        # No document text, local path or parser traceback is returned to clients.
        sys.stdout.buffer.write(json.dumps(dict(error="Document extraction rejected", reason=str(exc)[:300])).encode("utf-8"))
        sys.exit(2)
