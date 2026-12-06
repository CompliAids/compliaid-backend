import concurrent.futures
import datetime
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

base = Path(__file__).resolve().parent
out = base / "library"
out.mkdir(exist_ok=True)
records_file = out / "sources.json"
saved = json.loads(records_file.read_text(encoding="utf8")) if records_file.exists() else {}
items = {}
pdfinfo = Path(os.environ["USERPROFILE"]) / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/poppler/Library/bin/pdfinfo.exe"

def add(url, title, ids):
    if url not in items:
        items[url] = {"title": title, "ids": ids}

for catalog in ["DOWNLOADS.md", "CURRENT-EDITIONS.md", "01-source-register.md"]:
    for line in (base / catalog).read_text(encoding="utf8").splitlines():
        ids = ",".join(re.findall(r"\b[BPSFLT]\d\d\b", line.split("|",2)[1] if line.startswith("|") else line.split("·",1)[0]))
        for title, url in re.findall(r"\[([^\]]+)\]\((https?://[^ )]+)\)", line):
            add(url, title, ids)
add("https://nass.gov.ng/documents/download/11261", "House proceedings on BOFIA amendments 10 June 2026", "B11")
extras = base / "_extra.json"
if extras.exists():
    for url,title,ids in json.loads(extras.read_text(encoding="utf8")):
        add(url,title,ids)

def validate_pdf(path):
    p = subprocess.run([str(pdfinfo),str(path)], capture_output=True)
    pages = re.search(rb"Pages:\s+(\d+)", p.stdout)
    if p.returncode or not pages or int(pages[1]) == 0:
        raise ValueError("PDF page tree could not be read")
    return int(pages[1])

def fetch(entry):
    url, details = entry
    row = dict(details)
    temp = None
    try:
        if url in saved and saved[url].get("file") and (out / saved[url]["file"]).is_file():
            return url,saved[url]
        with tempfile.NamedTemporaryFile(dir=out, delete=False) as f:
            temp = Path(f.name)
        limit = "300" if url == "https://ncc.gov.ng/media/1085/view" else "90"
        p = subprocess.run(["curl.exe","--silent","--show-error","--fail","--location","--proto","=https","--proto-redir","=https","--connect-timeout","15","--max-time",limit,"--output",str(temp),"--write-out","%{url_effective}",url],capture_output=True)
        row["retrieved_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        row["resolved_url"] = p.stdout.decode(errors="replace")
        if p.returncode:
            raise ValueError(p.stderr.decode(errors="replace").strip())
        data = temp.read_bytes()
        if b"%PDF-" in data[:128]:
            row["pages"] = validate_pdf(temp)
            folder = "PDFs"
            ext = ".pdf"
        else:
            if url.lower().endswith(".pdf") or url.endswith("/view") or "/documents/download/" in url:
                raise ValueError("Expected PDF, received other content")
            raw = data.decode("utf8","replace")
            title = re.search(r"<title\b[^>]*>(.*?)</title>",raw,re.I|re.S)
            if not title:
                raise ValueError("Unrecognised response; no HTML title or PDF header")
            row["page_title"] = html.unescape(re.sub(r"\s+", " ", title[1])).strip()
            if re.search(r"just a moment|access denied|page not found|^404|attention required|security verification|robot check",row["page_title"],re.I):
                raise ValueError("Publisher returned " + row["page_title"])
            folder = "Web-pages"
            ext = ".html"
        slug = re.sub("[^a-z0-9]+","-",row["title"].lower()).strip("-")[:78].rstrip("-")
        suffix = hashlib.sha256(url.encode()).hexdigest()[:6]
        filename = f"{row['ids'].replace(',','-') or 'index'}_{slug}_{suffix}{ext}"
        target = out / folder / filename
        target.parent.mkdir(exist_ok=True)
        temp.replace(target)
        row.update(file=target.relative_to(out).as_posix(), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    except (OSError,ValueError) as e:
        row["error"] = str(e)
    finally:
        if temp:
            temp.unlink(missing_ok=True)
    return url, row

with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
    for future in concurrent.futures.as_completed([pool.submit(fetch, entry) for entry in items.items()]):
        url,row = future.result()
        saved[url] = row
        records_file.write_text(json.dumps(saved,indent=2,ensure_ascii=False), encoding="utf8")
        print(row["title"].encode("ascii","replace").decode(), row.get("error",row.get("file")),flush=True)
