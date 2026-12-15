"""Provider-neutral, bounded ZIP/manifest contract. No network, extraction to disk or execution."""
from datetime import datetime, timezone, timedelta
import io
import json
from pathlib import PurePosixPath
import re
import stat
from uuid import UUID
import zipfile
from . import service
from .evidence import Invalid, LIMIT, string, iso_day

VERSION="evidence-bundle/1"
MAX_FILES=10
MAX_MANIFEST=65536
MEDIA={".pdf":"application/pdf",".txt":"text/plain",".csv":"text/csv",".json":"application/json",
    ".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg"}
KINDS={"account_roster","access_review","configuration","audit_log","policy","other"}


class BundleInvalid(Invalid):
    def __init__(self,code,message): super().__init__(message); self.code=code


def fail(code,message): raise BundleInvalid(code,message)


def exact(value,keys,label):
    if not isinstance(value,dict) or set(value)!=set(keys): fail("bundle_manifest_invalid","Unexpected or missing "+label+" fields")


def digest(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9a-fA-F]{64}",value): fail("bundle_manifest_invalid","Supply a SHA-256 hex digest")
    return value.lower()


def identity(value):
    try:
        result=str(UUID(value))
        if result!=value: raise ValueError()
        return result
    except (ValueError,TypeError,AttributeError): fail("bundle_manifest_invalid","Use a canonical UUID")


def slug(value,label):
    if not isinstance(value,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}",value): fail("bundle_manifest_invalid","Invalid "+label)
    return value


def instant(value):
    try:
        value=string(value,"capture timestamp",60)
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        if result.tzinfo is None or result.utcoffset() is None: raise ValueError()
        return result
    except (ValueError,TypeError): fail("bundle_manifest_invalid","Capture timestamps require a UTC offset")


def scope(case):
    return {k:case[k] for k in ("workspace","entity","application","environment","start","end")}


def validate(manifest,case):
    exact(manifest,{"schema_version","bundle_id","workspace_id","collector","scope","capture","files","warnings"},"manifest")
    if manifest["schema_version"]!=VERSION: fail("bundle_manifest_invalid","Unsupported evidence-bundle schema version")
    identity(manifest["bundle_id"])
    if identity(manifest["workspace_id"])!=case["workspace"]: fail("bundle_scope_mismatch","Bundle belongs to a different workspace")
    target=manifest["scope"]
    exact(target,{"entity","application","environment","start","end"},"scope")
    for key in target:
        string(target[key],key)
        if target[key]!=case[key]: fail("bundle_scope_mismatch","Bundle entity, application, environment or period differs")
    if iso_day(target["start"])>iso_day(target["end"]): fail("bundle_scope_mismatch","Invalid bundle period")
    collector=manifest["collector"]
    exact(collector,{"name","version","provider","mode","permissions"},"collector")
    slug(collector["name"],"collector name"); slug(collector["provider"],"provider namespace")
    version=string(collector["version"],"collector version",60)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,59}",version): fail("bundle_manifest_invalid","Invalid collector version")
    if collector["mode"]!="read_only": fail("bundle_manifest_invalid","Only declared read-only collection is accepted")
    permissions=collector["permissions"]
    if (not isinstance(permissions,list) or not 1<=len(permissions)<=30 or any(not isinstance(p,str) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,100}",p) for p in permissions)
            or len(set(permissions))!=len(permissions)):
        fail("bundle_manifest_invalid","List unique permission identifiers; never include credentials")
    capture=manifest["capture"]; exact(capture,{"started_at","completed_at"},"capture")
    start,end=instant(capture["started_at"]),instant(capture["completed_at"])
    if start>end or end>datetime.now(timezone.utc)+timedelta(minutes=5): fail("bundle_manifest_invalid","Capture window is unordered or in the future")
    files=manifest["files"]
    if not isinstance(files,list) or not 1<=len(files)<=MAX_FILES: fail("bundle_manifest_invalid","Include 1 to 10 evidence files")
    ids=set(); total=0
    for item in files:
        exact(item,{"file_id","path","sha256","size","media_type","evidence_kind","captured_at"},"file")
        fid=slug(item["file_id"],"file ID")
        if fid in ids: fail("bundle_manifest_invalid","File IDs must be unique")
        ids.add(fid)
        path=item["path"]
        if not isinstance(path,str): fail("bundle_manifest_invalid","Invalid archive member path")
        suffix=PurePosixPath(path).suffix
        if suffix not in MEDIA or path!="files/"+fid+suffix or item["media_type"]!=MEDIA[suffix]:
            fail("bundle_manifest_invalid","Use an accepted evidence extension and its matching media type")
        digest(item["sha256"])
        if type(item["size"]) is not int or not 1<=item["size"]<=LIMIT: fail("bundle_size_limit","Invalid declared file size")
        total+=item["size"]
        if not isinstance(item["evidence_kind"],str) or item["evidence_kind"] not in KINDS: fail("bundle_manifest_invalid","Unsupported evidence kind")
        if not start<=instant(item["captured_at"])<=end: fail("bundle_manifest_invalid","File capture time must be within the capture window")
    if total>LIMIT: fail("bundle_size_limit","Total uncompressed evidence exceeds 5 MiB")
    warnings=manifest["warnings"]
    if not isinstance(warnings,list) or len(warnings)>30: fail("bundle_manifest_invalid","Use at most 30 warning codes")
    for warning in warnings: slug(warning,"warning code")
    encoded=service.canonical(manifest).encode()
    if len(encoded)>MAX_MANIFEST: fail("bundle_size_limit","Manifest exceeds 64 KiB")
    return manifest


def preview(manifest,case,archive_sha256,archive_size):
    validate(manifest,case)
    if type(archive_size) is not int or not 1<=archive_size<=LIMIT: fail("bundle_size_limit","Archive must be 1 byte to 5 MiB")
    result=dict(protocol=VERSION,bundle_id=manifest["bundle_id"],workspace_id=case["workspace"],assessment_id=case["id"],
        manifest_sha256=service.digest(service.canonical(manifest).encode()),archive_sha256=digest(archive_sha256),archive_size=archive_size,
        scope_sha256=service.digest(service.canonical(scope(case)).encode()))
    return dict(result,preview_sha256=service.digest(service.canonical(result).encode()),file_count=len(manifest["files"]),
        declared_read_only=True,source_claims_verified=False,requires_customer_upload_approval=True)


def parse(data,case):
    if not 0<len(data)<=LIMIT: fail("bundle_size_limit","Archive must be 1 byte to 5 MiB")
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value: fail("bundle_manifest_invalid","Duplicate JSON keys are not allowed")
            value[key]=item
        return value
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries=archive.infolist()
            if not 2<=len(entries)<=MAX_FILES+1: fail("bundle_archive_invalid","Unexpected archive member count")
            names=[e.filename for e in entries]
            if len(set(n.casefold() for n in names))!=len(names) or "manifest.json" not in names:
                fail("bundle_archive_invalid","Missing manifest or duplicate archive member names")
            for entry in entries:
                mode=stat.S_IFMT(entry.external_attr>>16)
                if (entry.is_dir() or mode not in (0,stat.S_IFREG) or entry.flag_bits & 0x41
                    or entry.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)
                    or not (entry.filename=="manifest.json" or re.fullmatch(r"files/[a-z][a-z0-9_-]{0,39}\.(?:pdf|txt|csv|json|docx|xlsx|png|jpg|jpeg)",entry.filename))):
                    fail("bundle_archive_invalid","Unsafe, encrypted, nested or unsupported archive member")
            info=archive.getinfo("manifest.json")
            if info.file_size>MAX_MANIFEST or sum(e.file_size for e in entries)>LIMIT+MAX_MANIFEST:
                fail("bundle_size_limit","Archive expanded-size limit exceeded")
            with archive.open(info) as stream: raw=stream.read(MAX_MANIFEST+1)
            if len(raw)>MAX_MANIFEST: fail("bundle_size_limit","Manifest exceeds 64 KiB")
            manifest=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=unique,parse_constant=lambda _:fail("bundle_manifest_invalid","Invalid JSON constant"))
            validate(manifest,case)
            if set(names)!={"manifest.json",*(i["path"] for i in manifest["files"])}:
                fail("bundle_archive_invalid","Archive contents differ from the manifest")
            files={}
            for item in manifest["files"]:
                if archive.getinfo(item["path"]).file_size!=item["size"]: fail("bundle_file_integrity","Archive file size differs from manifest")
                with archive.open(item["path"]) as stream: content=stream.read(item["size"]+1)
                if len(content)!=item["size"] or service.digest(content)!=digest(item["sha256"]):
                    fail("bundle_file_integrity","Archive file bytes differ from manifest")
                files[item["file_id"]]=content
            return manifest,files
    except BundleInvalid: raise
    except (zipfile.BadZipFile,RuntimeError,ValueError,UnicodeError,RecursionError,NotImplementedError,OSError) as exc:
        raise BundleInvalid("bundle_archive_invalid","Unreadable ZIP or manifest JSON") from exc


def build(manifest,files):
    """Local packaging helper; performs no upload and uses deterministic ZIP timestamps."""
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        payload={"manifest.json":service.canonical(manifest).encode(),**{i["path"]:files[i["file_id"]] for i in manifest["files"]}}
        for path,data in sorted(payload.items()):
            archive.writestr(zipfile.ZipInfo(path,date_time=(1980,1,1,0,0,0)),data,compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()
