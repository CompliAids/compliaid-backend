"""Import the workspace research archive into an edition-addressed SQLite index."""
import hashlib
import io
import json
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from pypdf import PdfReader
from .evidence import Invalid, iso_day, string

ROOT = Path(__file__).resolve().parents[1] / "research"
B02 = "057d6c205c03a37ab03ea761fb51ac2e7c4c6eff454cbae1d182cacd73031ade"

class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def add_passage(db, sha, page, locator, body, title):
    pid = sha + "/" + locator
    db.execute("INSERT INTO passage(id,edition,page,locator,text,quality) VALUES(?,?,?,?,?,?)",
               (pid, sha, page, locator, body, "extracted" if body else "needs_page_review"))
    if body:
        db.execute("INSERT INTO search VALUES(?,?,?)", (pid, title, body))


def index_edition(db, sha, meta, data, ext):
    title = meta["title"]
    quality = "unverified" if "faq" in meta["file"].lower() else "research_copy"
    db.execute("INSERT INTO edition(hash,title,ids,format,quality,original) VALUES(?,?,?,?,?,?)", (sha, title, meta["ids"], ext, quality, data))
    if ext == ".html":
        html = Visible()
        html.feed(data.decode("utf-8", errors="replace"))
        add_passage(db, sha, None, "web", "\n".join(html.parts), title)
        return
    if ext != ".pdf":
        raise ValueError("Unsupported archive format")
    for i, pdf_page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
        body = (pdf_page.extract_text() or "").replace("\x00", "").strip()
        add_passage(db, sha, i, f"page:{i}", body, title)
        if sha == B02 and i == 34:
            for letter, following in (("b", "c"), ("c", "d")):
                matched = re.search(r"(?ms)^" + letter + r"\.\s+(.*?)^" + following + r"\.\s", body)
                if not matched:
                    raise ValueError("C08 provision locator requires editorial review")
                add_passage(db, sha, i, f"III.1.1.{letter}", matched[1].strip(), title)


def import_library(db):
    base = ROOT / "library"
    manifest = json.loads((base / "sources.json").read_text(encoding="utf-8-sig"))
    for url, m in manifest.items():
        sha, issue = None, m.get("error")
        if not issue and m.get("file"):
            try:
                path = (base / m["file"]).resolve()
                if not path.is_relative_to(base):
                    raise ValueError("Archive path outside library")
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                if digest != m["sha256"]:
                    raise ValueError("Checksum differs from manifest")
                with db:
                    if not db.execute("SELECT 1 FROM edition WHERE hash=?", (digest,)).fetchone():
                        index_edition(db, digest, m, data, path.suffix.lower())
                sha = digest
            except Exception as exc:
                issue = f"{type(exc).__name__}: {exc}"
        with db:
            db.execute("INSERT OR REPLACE INTO retrieval(url,date,resolved,filename,hash,issue) VALUES(?,?,?,?,?,?)",
                       (url, m.get("retrieved_utc",""), m.get("resolved_url"), m.get("file"), sha,
                        issue or (None if sha else "No archived file")))
    with db:
        for line in (ROOT / "03-controls.md").read_text(encoding="utf-8-sig").splitlines():
            if re.match(r"^\| C\d{2} ", line):
                name, mapping, owner, procedure = [part.strip() for part in line.strip("|").split("|")]
                cid, title = name.split(" ", 1)
                db.execute("INSERT OR REPLACE INTO control(id,title,mapping,owner_evidence,procedure) VALUES(?,?,?,?,?)", (cid,title,mapping,owner,procedure))
        seed_history(db)
    return {k:db.execute(sql).fetchone()[0] for k,sql in {
        "editions":"SELECT count(*) FROM edition", "passages":"SELECT count(*) FROM passage",
        "needs_page_review":"SELECT count(*) FROM passage WHERE quality='needs_page_review'",
        "acquisition_or_import_issues":"SELECT count(*) FROM retrieval WHERE issue IS NOT NULL",
        "controls":"SELECT count(*) FROM control"}.items()}


def seed_history(db):
    seed_iam_passages(db)
    seed_assurance_passages(db)
    if db.execute("SELECT 1 FROM passage WHERE id=?",(B02+"/III.1.1.b",)).fetchone():
        for letter in ("b","c"):
            db.execute("INSERT OR IGNORE INTO provision_history(series,start_date,passage_id,date_basis,recorded_by,rationale) VALUES(?,?,?,?,?,?)",
                       ("B02.III.1.1."+letter,"2024-07-01",B02+"/III.1.1."+letter,B02+"/page:1",
                        "C08 research record v0.1","Cover letter sets the full-compliance date. Licence mapping pending."))


def seed_iam_passages(db):
    """Add exact paragraph locators from the hash-pinned native-text pages, without replacing history."""
    for page, section, letter, following in ((34,"1.1","d","e"),(34,"1.1","e","f"),(35,"1.2","d","e")):
        loc = f"III.{section}.{letter}"
        pid = B02+"/"+loc
        if not db.execute("SELECT 1 FROM passage WHERE id=?",(pid,)).fetchone():
            source = db.execute("SELECT p.text,e.title FROM passage p JOIN edition e ON e.hash=p.edition WHERE p.id=?",(B02+f"/page:{page}",)).fetchone()
            if not source:
                continue
            matched = re.search(r"(?ms)^"+letter+r"\.\s+(.*?)^"+following+r"\.\s",source["text"])
            if not matched:
                raise ValueError("IAM paragraph locator requires editorial review")
            add_passage(db,B02,page,loc,matched[1].strip(),source["title"])
        if db.execute("SELECT 1 FROM passage WHERE id=?",(B02+"/page:1",)).fetchone():
            db.execute("INSERT OR IGNORE INTO provision_history(series,start_date,passage_id,date_basis,recorded_by,rationale) VALUES(?,?,?,?,?,?)",
                ("B02."+loc,"2024-07-01",pid,B02+"/page:1","IAM batch 1 research mapping",
                 "Cover letter full-compliance date; applicability confirm by licence and pending legal review."))


def seed_assurance_passages(db):
    """Index the four paragraph boundaries in the archived B02 section 2.2."""
    source = db.execute("SELECT p.text,e.title FROM passage p JOIN edition e ON e.hash=p.edition WHERE p.id=?",(B02+"/page:15",)).fetchone()
    if not source:
        return
    section = source["text"].split("2.2. Vulnerability Identification",1)
    if len(section)!=2:
        raise ValueError("Assurance source section requires editorial review")
    for number, following in (("i","ii"),("ii","iii"),("iii","iv"),("iv",None)):
        loc = "2.2."+number
        pid = B02+"/"+loc
        if not db.execute("SELECT 1 FROM passage WHERE id=?",(pid,)).fetchone():
            boundary = r"^"+following+r"\.\s" if following else r"\Z"
            matched = re.search(r"(?ms)^"+number+r"\.\s+(.*?)(?="+boundary+r")",section[1])
            if not matched or not matched[1].strip():
                raise ValueError("Assurance paragraph locator requires editorial review")
            add_passage(db,B02,15,loc,matched[1].strip(),source["title"])
        if db.execute("SELECT 1 FROM passage WHERE id=?",(B02+"/page:1",)).fetchone():
            db.execute("INSERT OR IGNORE INTO provision_history(series,start_date,passage_id,date_basis,recorded_by,rationale) VALUES(?,?,?,?,?,?)",
                ("B02."+loc,"2024-07-01",pid,B02+"/page:1","Assurance batch 2 research mapping",
                 "Cover letter full-compliance date; applicability confirm by licence and pending legal review."))


def record_revision(db, entry):
    fields = ("series","start_date","passage_id","date_basis","recorded_by","rationale")
    values = [string(entry.get(k),k,2000) for k in fields]
    iso_day(values[1])
    for pid in values[2:4]:
        source = db.execute("SELECT p.text,e.quality FROM passage p JOIN edition e ON e.hash=p.edition WHERE p.id=?",(pid,)).fetchone()
        if not source or not source["text"] or source["quality"]=="unverified":
            raise Invalid("Select an indexed passage with a verified source for the revision and its date basis")
    current = db.execute("SELECT passage_id FROM provision_history WHERE series=? AND start_date=?",
                         values[:2]).fetchone()
    if current:
        raise Invalid("A revision already exists for that series and date")
    db.execute("INSERT INTO provision_history(series,start_date,passage_id,date_basis,recorded_by,rationale) VALUES(?,?,?,?,?,?)",values)


def as_of(db, series, day):
    row = db.execute("SELECT * FROM provision_history WHERE series=? AND start_date<=? ORDER BY start_date DESC LIMIT 1",
                     (series,iso_day(day))).fetchone()
    return dict(row) if row else None


def search(db, query):
    words = re.findall(r"\w+", query)[:12]
    if not words:
        return []
    match = " AND ".join('"'+w+'"' for w in words)
    return [dict(r) for r in db.execute("""SELECT p.id,p.locator,p.page,p.quality AS transcription_status,e.title,e.ids,e.quality,
        snippet(search,2,'[',']',' ... ',20) AS excerpt FROM search
        JOIN passage p ON p.id=search.id JOIN edition e ON e.hash=p.edition
        WHERE search MATCH ? ORDER BY rank LIMIT 40""",(match,))]


def citation(db, locator):
    row = db.execute("SELECT id,page,locator,text FROM passage WHERE id=?", (B02+"/"+locator,)).fetchone()
    if not row:
        raise ValueError("Import the regulatory library and required source locators before assessing this control")
    sources = db.execute("SELECT url,filename,date FROM retrieval WHERE hash=? ORDER BY url,date", (B02,))
    return {**dict(row), "source":"B02", "edition_sha256":B02, "retrievals":[dict(r) for r in sources]}


def ocr_library(db):
    """Populate only missing text; keep machine transcriptions explicitly unreviewed."""
    results = {"transcribed":0,"blank":0,"errors":[]}
    editions = db.execute("SELECT DISTINCT edition FROM passage WHERE quality='needs_page_review'").fetchall()
    for (sha,) in editions:
        filename = db.execute("SELECT filename FROM retrieval WHERE hash=? LIMIT 1",(sha,)).fetchone()[0]
        path = (ROOT/"library"/filename).resolve()
        if not path.is_relative_to(ROOT/"library") or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            results["errors"].append({"file":filename,"issue":"Original unavailable or changed"})
            continue
        pages = [str(r[0]) for r in db.execute("SELECT page FROM passage WHERE quality='needs_page_review' AND edition=? AND page IS NOT NULL ORDER BY page",(sha,))]
        if not pages:
            continue
        command = ["powershell.exe","-NoProfile","-ExecutionPolicy","RemoteSigned","-File",
                   str(Path(__file__).with_name("ocr.ps1")),"-Document",str(path),"-Pages",",".join(pages)]
        title = db.execute("SELECT title FROM edition WHERE hash=?",(sha,)).fetchone()[0]
        try:
            job = subprocess.run(command, capture_output=True, timeout=max(90,15*len(pages)),check=True)
            with db:
                for line in job.stdout.decode("utf-8-sig").splitlines():
                    item = json.loads(line)
                    pid = f"{sha}/page:{item['page']}"
                    body = item["text"].strip()
                    if body:
                        changed = db.execute("UPDATE passage SET quality='ocr_unreviewed',text=? WHERE id=? AND quality='needs_page_review'",(body,pid)).rowcount
                        if changed:
                            db.execute("INSERT INTO search VALUES(?,?,?)",(pid,title,body))
                            results["transcribed"] += 1
                    else:
                        results["blank"] += 1
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            results["errors"].append({"file":filename,"issue":str(exc)})
    return results

