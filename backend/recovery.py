"""Coordinated SQLite/file backups and isolated, protection-aware restoration."""
from datetime import datetime
from contextlib import closing, contextmanager
import json
from pathlib import Path
import os
import shutil
import sqlite3
import time
from uuid import UUID, uuid4

from django.conf import settings
from django.db import connection, transaction
from django.http import JsonResponse
from django.utils import timezone

from . import models, reporting, service
from . import recovery_journal as journal
from .accounts import account_api, verified
from .evidence import string


def roots():
    from .storage_backends import local_recovery_root
    values = [journal.safe_root(getattr(settings, name)) for name in
        ("RECOVERY_BACKUP_ROOT", "RECOVERY_JOURNAL_ROOT", "RECOVERY_RESTORE_ROOT")]
    values.append(local_recovery_root())
    if any(a == b or a.is_relative_to(b) or b.is_relative_to(a) for i,a in enumerate(values) for b in values[i+1:]):
        journal.fail("recovery_roots_must_be_separate")
    return values


def folder(setting, identity):
    return journal.child(getattr(settings, setting), str(UUID(str(identity))))


@contextmanager
def db_open(path):
    with closing(sqlite3.connect(Path(path).absolute().as_uri()+"?mode=ro", uri=True, timeout=5)) as db:
        yield db


def migrations(db):
    return sorted(db.execute("SELECT app,name FROM django_migrations").fetchall())


def key_for(row):
    identity, workspace, key, digest, size, state = row
    expected = "objects/"+service.digest(workspace.encode())+"/"+UUID(identity).hex
    if key != expected or type(size) is not int or size < 0 or len(digest) != 64:
        journal.fail("recovery_invalid_object_reference")
    return key


def copy_verified(source, destination, digest, size):
    journal.safe_root(source)
    journal.safe_root(destination)
    destination.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with source.open("rb") as original, destination.open("xb") as copied:
        shutil.copyfileobj(original,copied,1024*1024)
        copied.flush()
        os.fsync(copied.fileno())
    if journal.file_hash(destination) != (digest,size):
        journal.fail("recovery_copy_integrity")


def object_inventory(db, private_root, copy_to=None):
    if db.execute("SELECT 1 FROM backend_privateblob WHERE storage_backend<>'local' LIMIT 1").fetchone():
        journal.fail("recovery_storage_backend_unsupported")
    output = []
    for row in db.execute("SELECT id,workspace,object_key,sha256,size,state FROM backend_privateblob ORDER BY id"):
        identity, workspace, key, digest, size, state = row
        key_for(row)
        path = journal.child(private_root, key)
        present = path.exists() and state != "purged"
        if present:
            actual = journal.file_hash(path)
            if actual != (digest, size):
                journal.fail("recovery_object_integrity")
            if copy_to:
                target = journal.child(copy_to, key)
                copy_verified(path,target,digest,size)
        elif state not in ("purged", "purging"):
            journal.fail("recovery_object_missing")
        output.append(dict(id=str(UUID(identity)), workspace=workspace, key=key, sha256=digest, size=size,
            state=state, present=present))
    return output


def integrity(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        journal.fail("recovery_database_integrity")
    queries = (
        "SELECT 1 FROM evidence e JOIN assessment a ON a.id=e.case_id JOIN backend_privateblob b ON b.id=e.blob_id WHERE a.workspace<>b.workspace LIMIT 1",
        "SELECT 1 FROM backend_auditpack p JOIN backend_compliancereport r ON r.id=p.report_id JOIN backend_privateblob b ON b.id=p.blob_id WHERE replace(b.workspace,'-','')<>r.workspace_id LIMIT 1",
        "SELECT 1 FROM backend_workspaceexport p JOIN backend_privateblob b ON b.id=p.blob_id WHERE replace(b.workspace,'-','')<>p.workspace_id LIMIT 1",
        "SELECT 1 FROM backend_auditordeliverable d JOIN backend_auditorengagement e ON e.handoff_id=d.engagement_id JOIN backend_dpcohandoff h ON h.id=e.handoff_id JOIN backend_compliancereport r ON r.id=h.report_id JOIN backend_privateblob b ON b.id=d.blob_id WHERE replace(b.workspace,'-','')<>r.workspace_id LIMIT 1",
    )
    if any(db.execute(sql).fetchone() for sql in queries):
        journal.fail("recovery_workspace_isolation")


def backup_platform(reason, actor="operator"):
    roots()
    if connection.vendor != "sqlite" or connection.in_atomic_block:
        journal.fail("recovery_requires_standalone_sqlite_command")
    journal.initialise()
    row = models.RecoveryBackup.objects.create(reason=string(reason,"reason",4000), actor=actor)
    destination = folder("RECOVERY_BACKUP_ROOT", row.pk)
    try:
        destination.mkdir(parents=True, exist_ok=False, mode=0o700)
        # SQLite IMMEDIATE reserves the writer while a separate reader copies committed data.
        # No Django writes occur inside this block until the snapshot and objects are complete.
        with transaction.atomic():
            head = journal.ensure()
            source_name = str(connection.settings_dict["NAME"])
            deadline = time.monotonic()+30
            def progress(status, remaining, total):
                if time.monotonic() > deadline:
                    journal.fail("recovery_snapshot_timeout")
            if source_name == ":memory:" or "mode=memory" in source_name:
                # Shared-cache in-memory SQLite cannot take a second reader backup while
                # this connection owns its writer lock. Native serialization is the same
                # database image, including FTS, without releasing the coordination lock.
                journal.write_new(destination/"database.sqlite3",connection.connection.serialize())
            else:
                with closing(sqlite3.connect(source_name, uri=source_name.startswith("file:"), timeout=5)) as source:
                    with closing(sqlite3.connect(destination/"database.sqlite3")) as target:
                        source.backup(target, pages=256, progress=progress, sleep=0.01)
                        target.execute("PRAGMA journal_mode=DELETE")
            with db_open(destination/"database.sqlite3") as snapshot:
                integrity(snapshot)
                from .storage_backends import local_recovery_root
                objects = object_inventory(snapshot, local_recovery_root(), destination)
                schema = migrations(snapshot)
            digest, size = journal.file_hash(destination/"database.sqlite3")
            manifest = dict(schema="platform-backup/1", id=str(row.pk), created_at=row.created_at.isoformat(),
                database=dict(sha256=digest,size=size), objects=objects, migrations=schema, journal=head,
                omissions=[dict(id=o["id"], state=o["state"]) for o in objects if not o["present"]],
                limitations=["Local unencrypted recovery copy; no remote replication or off-site storage is inferred.",
                    "Application secrets and processing dependencies are configured separately.",
                    "Unreferenced private files are excluded. Purging/purged missing payloads remain unavailable."])
            encoded = reporting.encoded(manifest)
            journal.write_new(destination/"manifest.json", encoded)
            journal.record("backup_created", dict(id=str(row.pk), manifest_sha256=service.digest(encoded)))
        row.status, row.manifest_sha256, row.database_sha256 = "ready",service.digest(encoded),digest
        row.object_count = sum(o["present"] for o in objects)
        row.total_bytes = size+sum(o["size"] for o in objects if o["present"])
    except Exception as exc:
        row.status, row.error_code = "failed", error_code(exc)
        raise
    finally:
        row.completed_at = timezone.now()
        row.save()
    return row


def error_code(exc):
    return str(exc)[:80] if isinstance(exc, service.Conflict) else "recovery_operation_failed"


def verify_backup(identity):
    roots()
    root = folder("RECOVERY_BACKUP_ROOT", identity)
    path = journal.child(root, "manifest.json")
    if not path.exists() or path.stat().st_size > 32*1024*1024:
        journal.fail("recovery_manifest_missing_or_large")
    encoded = path.read_bytes()
    manifest = json.loads(encoded)
    if manifest["schema"] != "platform-backup/1" or manifest["id"] != str(UUID(str(identity))):
        journal.fail("recovery_manifest_identity")
    head, events = journal.read()
    journal.validate_anchor(head, events)
    saved = manifest["journal"]
    if (head["journal_id"] != saved["journal_id"] or type(saved["sequence"]) is not int
            or not 1 <= saved["sequence"] <= len(events) or events[saved["sequence"]-1]["sha256"] != saved["sha256"]):
        journal.fail("recovery_journal_checkpoint_mismatch")
    if not any(e["kind"] == "backup_created" and e["payload"] == dict(id=manifest["id"],manifest_sha256=service.digest(encoded)) for e in events):
        journal.fail("recovery_manifest_not_attested")
    if journal.file_hash(journal.child(root,"database.sqlite3")) != (manifest["database"]["sha256"],manifest["database"]["size"]):
        journal.fail("recovery_database_hash")
    with db_open(root/"database.sqlite3") as db:
        integrity(db)
        if [list(r) for r in migrations(db)] != manifest["migrations"]:
            journal.fail("recovery_schema_manifest_mismatch")
        with connection.cursor() as cursor:
            cursor.execute("SELECT app,name FROM django_migrations")
            current = sorted(cursor.fetchall())
        if migrations(db) != current:
            journal.fail("recovery_schema_version_mismatch")
        anchor = db.execute("SELECT journal_id FROM backend_recoveryanchor WHERE id=1").fetchone()
        if not anchor or str(UUID(anchor[0])) != head["journal_id"]:
            journal.fail("recovery_journal_identity_mismatch")
        if object_inventory(db, root) != manifest["objects"]:
            journal.fail("recovery_object_manifest_mismatch")
    expected = {"manifest.json", "database.sqlite3"} | {o["key"] for o in manifest["objects"] if o["present"]}
    for path in root.rglob("*"):
        journal.safe_root(path)
        if path.is_file() and path.relative_to(root).as_posix() not in expected:
            journal.fail("recovery_unexpected_backup_file")
    return manifest, head, events


def protection(events):
    states, holds, targets = {}, {}, {}
    def add_state(value):
        wid = value["workspace_id"]
        old = states.get(wid)
        if old and (old["revision"] == value["revision"] and old["state"] != value["state"]
                or old["state"] == "closed" and value["state"] != "closed"):
            journal.fail("recovery_lifecycle_intent_conflict")
        if not old or value["revision"] >= old["revision"]:
            states[wid] = value
    def add_target(value, state):
        key = (value["kind"], value["target_id"])
        old = targets.get(key)
        if old and (old["sha256"] != value["sha256"] or old["workspace_id"] != value["workspace_id"]):
            journal.fail("recovery_tombstone_conflict")
        if not old or old["state"] != "purged":
            targets[key] = dict(value, state=state)
    for event in events:
        kind, value = event["kind"], event["payload"]
        if kind == "baseline":
            for v in value["workspaces"]: add_state(v)
            for v in value["holds"]: holds[v["id"]] = v
            for v in value["tombstones"]: add_target(v,v["state"])
        elif kind == "workspace_state": add_state(value)
        elif kind == "legal_hold": holds[value["id"]] = value
        elif kind == "purge_intent":
            for v in value["targets"]: add_target(v,"purging")
        elif kind == "purge_deleted": add_target(value,"purged")
    return states, holds, targets


def reconcile(db, private_root, events):
    states, holds, targets = protection(events)
    now = timezone.now().isoformat()
    counts = dict(workspace_states=0, preserved_holds=0, purged_payloads=0, pending_purges=0, dependent_exports_removed=0)
    for wid, value in states.items():
        workspace = UUID(wid).hex
        row = db.execute("SELECT state,lifecycle_revision FROM backend_workspace WHERE id=?",(workspace,)).fetchone()
        if not row: continue  # Data created after the backup is not invented by recovery.
        if row[0] == "closed" and value["state"] != "closed":
            journal.fail("recovery_lifecycle_intent_conflict")
        if value["revision"] >= row[1]:
            db.execute("UPDATE backend_workspace SET state=?,lifecycle_revision=?,closing_at=?,closed_at=? WHERE id=?",
                (value["state"],value["revision"],value.get("closing_at"),value.get("closed_at"),workspace))
            counts["workspace_states"] += 1
            existing = db.execute("SELECT state FROM backend_workspacelifecycleevent WHERE workspace_id=? AND revision=?",(workspace,value["revision"])).fetchone()
            if existing and existing[0] != value["state"]:
                journal.fail("recovery_lifecycle_intent_conflict")
            if not existing:
                db.execute("INSERT INTO backend_workspacelifecycleevent(workspace_id,revision,previous_state,state,reason,actor,effects,created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (workspace,value["revision"],value.get("previous_state","unknown"),value["state"],
                        value.get("reason","Recovery protection baseline"),value.get("actor","recovery"),json.dumps(value.get("effects",{})),now))
    for identity,value in holds.items():
        hid, wid = UUID(identity).hex,UUID(value["workspace_id"]).hex
        if not db.execute("SELECT 1 FROM backend_workspace WHERE id=?",(wid,)).fetchone(): continue
        db.execute("INSERT OR IGNORE INTO backend_legalhold(id,workspace_id,scope,target_id,reason,reference,created_by,created_at,preserved_evidence_ids) VALUES(?,?,?,?,?,?,?,?,?)",
            (hid,wid,value["scope"],value["target_id"],value["reason"],value["reference"],value["created_by"],value["created_at"],json.dumps(value.get("preserved_evidence_ids",[]))))
        recorded=db.execute("SELECT preserved_evidence_ids FROM backend_legalhold WHERE id=?",(hid,)).fetchone()[0]
        preserved=set(json.loads(recorded))|set(value.get("preserved_evidence_ids",[]))
        db.execute("UPDATE backend_legalhold SET preserved_evidence_ids=? WHERE id=?",(json.dumps(sorted(preserved)),hid))
        db.execute("DELETE FROM backend_holdrelease WHERE hold_id=?",(hid,))
        counts["preserved_holds"] += 1

    def mark(kind, identity, state, expected=None):
        table, status, digest = ("evidence","status","digest") if kind == "evidence" else (
            "backend_auditpack" if kind == "audit_pack" else "backend_analystartifact" if kind=="analyst_artifact" else "backend_auditordeliverable" if kind=="auditor_deliverable" else "backend_workspaceexport","content_status","sha256")
        identity = identity if kind == "evidence" else UUID(identity).hex
        row = db.execute(f"SELECT blob_id,{digest},{status} FROM {table} WHERE id=?",(identity,)).fetchone()
        if not row: return
        if expected:
            if row[1] != expected["sha256"] or (str(UUID(row[0])) if row[0] else None) != expected["blob_id"]:
                journal.fail("recovery_tombstone_integrity")
            if kind == "evidence":
                scope = db.execute("SELECT a.workspace FROM assessment a JOIN evidence e ON e.case_id=a.id WHERE e.id=?",(identity,)).fetchone()[0]
            elif kind == "audit_pack":
                scope = str(UUID(db.execute("SELECT r.workspace_id FROM backend_compliancereport r JOIN backend_auditpack p ON p.report_id=r.id WHERE p.id=?",(identity,)).fetchone()[0]))
            elif kind == "analyst_artifact":
                scope = str(UUID(db.execute("SELECT r.workspace_id FROM backend_analystrun r JOIN backend_analystartifact a ON a.run_id=r.id WHERE a.id=?",(identity,)).fetchone()[0]))
            elif kind == "auditor_deliverable":
                scope=str(UUID(db.execute("SELECT r.workspace_id FROM backend_compliancereport r JOIN backend_dpcohandoff h ON h.report_id=r.id JOIN backend_auditorengagement e ON e.handoff_id=h.id JOIN backend_auditordeliverable d ON d.engagement_id=e.handoff_id WHERE d.id=?",(identity,)).fetchone()[0]))
            else:
                scope = str(UUID(db.execute("SELECT workspace_id FROM backend_workspaceexport WHERE id=?",(identity,)).fetchone()[0]))
            if scope != expected["workspace_id"]:
                journal.fail("recovery_tombstone_integrity")
        if row[2] == "purged": state = "purged"
        db.execute(f"UPDATE {table} SET {status}=?,purged_at=? WHERE id=?",(state,now if state=="purged" else None,identity))
        if kind == "evidence":
            db.execute("DELETE FROM exhibit WHERE version=?",(identity,))
            if state == "purged": db.execute("UPDATE evidence SET original=X'' WHERE id=?",(identity,))
        elif kind == "audit_pack" and state == "purged":
            db.execute("UPDATE backend_auditpack SET archive=X'' WHERE id=?",(identity,))
        if row[0]:
            blob = db.execute("SELECT id,workspace,object_key,sha256,size,state FROM backend_privateblob WHERE id=?",(row[0],)).fetchone()
            path = journal.child(private_root,key_for(blob))
            if state == "purged" and path.exists(): path.unlink()  # Only an isolated candidate's validated single file.
            db.execute("UPDATE backend_privateblob SET state=?,purged_at=?,scan_token=NULL,scan_revision=scan_revision+1 WHERE id=?",
                (state,now if state=="purged" else None,row[0]))
        counts["purged_payloads" if state == "purged" else "pending_purges"] += 1

    for (kind, identity), value in targets.items(): mark(kind,identity,value["state"],value)
    affected = {identity for kind,identity in targets if kind=="evidence"}
    affected_packs = {identity for kind,identity in targets if kind=="audit_pack"}
    affected_analyst = {identity for kind,identity in targets if kind=="analyst_artifact"}
    for aid,manifest in db.execute("SELECT a.id,r.manifest FROM backend_analystartifact a JOIN backend_analystrun r ON r.id=a.run_id").fetchall():
        if set(json.loads(manifest).get("evidence_ids",[])) & affected:
            mark("analyst_artifact",aid,"purged"); affected_analyst.add(str(UUID(aid)))
            counts["dependent_exports_removed"] += 1
    for pid, snap in db.execute("SELECT p.id,r.snapshot FROM backend_auditpack p JOIN backend_compliancereport r ON r.id=p.report_id").fetchall():
        if any(v["id"] in affected for v in json.loads(snap)["evidence"]):
            mark("audit_pack",pid,"purged"); affected_packs.add(str(UUID(pid)))
            counts["dependent_exports_removed"] += 1
    for xid, inventory in db.execute("SELECT id,inventory FROM backend_workspaceexport").fetchall():
        value = json.loads(inventory)
        if (set(value.get("evidence_ids",[])) & affected or set(value.get("included_audit_pack_ids",[])) & affected_packs
                or set(value.get("included_analyst_artifact_ids",[])) & affected_analyst):
            mark("workspace_export",xid,"purged"); counts["dependent_exports_removed"] += 1
    # Never revive old credentials, grants, worker leases or email deliveries.
    db.execute("UPDATE auth_user SET is_active=0,password='!recovery-disabled'")
    db.execute("UPDATE backend_membership SET active=0")
    grants=db.execute("SELECT id,revision FROM backend_accessgrant WHERE status IN ('active','offered','requested')").fetchall()
    for gid,revision in grants:
        db.execute("UPDATE backend_accessgrant SET status='revoked',revoked_at=?,revision=revision+1 WHERE id=?",(now,gid))
        db.execute("INSERT INTO backend_accessgrantevent(grant_id,revision,action,actor_id,reason,request_id,created_at) VALUES(?,?,?,NULL,?,NULL,?)",
            (gid,revision+1,"recovery_revoked","Fresh customer approval is required after recovery",now))
    counts["access_grants_revoked"]=len(grants)
    # Restored global source approval must not revive a later-withdrawn publication.
    approved=db.execute("""SELECT p.id FROM backend_librarypublication p
        WHERE EXISTS (SELECT 1 FROM backend_librarypublicationevent e WHERE e.publication_id=p.id AND e.action='published')
        AND NOT EXISTS (SELECT 1 FROM backend_librarypublicationevent e WHERE e.publication_id=p.id AND e.action='withdrawn')""").fetchall()
    for (pid,) in approved:
        db.execute("""INSERT INTO backend_librarypublicationevent(publication_id,action,actor_id,reason,created_at)
            VALUES(?,'withdrawn',NULL,?,?)""",(pid,"Recovery requires fresh independent source publication review",now))
    counts["library_publications_withdrawn"]=len(approved)
    # Restored document approvals cannot revive later withdrawals or stale customer inputs.
    document_resets=0
    for table,column in (("backend_documenttemplate","template_id"),("backend_documentinputversion","inputs_id"),("backend_workspacedocumentversion","draft_id")):
        rows=db.execute(f"SELECT v.id,v.sha256 FROM {table} v WHERE EXISTS (SELECT 1 FROM backend_documentreview r WHERE r.{column}=v.id AND r.outcome='approved') AND NOT EXISTS (SELECT 1 FROM backend_documentreview r WHERE r.{column}=v.id AND r.outcome='withdrawn')").fetchall()
        for identity,sha in rows:
            db.execute(f"INSERT INTO backend_documentreview(id,{column},outcome,reason,payload_sha256,support_sha256,actor_id,created_at) VALUES(?,?,'withdrawn',?,?,?,NULL,?)",
                (uuid4().hex,identity,"Recovery requires fresh independent document review",sha,"",now))
            document_resets+=1
    for table in ("backend_documentinput","backend_workspacedocument"):
        db.execute(f"UPDATE {table} SET review_epoch=review_epoch+1")
    counts["document_approvals_withdrawn"]=document_resets
    # Restores never revive an old privacy closure or silently restart source polling.
    db.execute("""INSERT INTO backend_operationalrecordversion(record_id,revision,payload,sha256,actor_id,created_at)
        SELECT r.id,r.revision+1,v.payload,v.sha256,v.actor_id,? FROM backend_operationalrecord r
        JOIN backend_operationalrecordversion v ON v.record_id=r.id AND v.revision=r.revision
        WHERE r.status IN ('closed','awaiting_review')""",(now,))
    counts['operational_reviews_reset']=db.execute("UPDATE backend_operationalrecord SET status='open',revision=revision+1 WHERE status IN ('closed','awaiting_review')").rowcount
    db.execute("UPDATE backend_regulatorywatch SET active=0")
    db.execute("UPDATE backend_analystrun SET review_epoch=review_epoch+1")
    db.execute("UPDATE backend_analystlease SET token=NULL,expires_at=NULL")
    counts["analyst_reviews_reset"]=db.execute("SELECT COUNT(*) FROM backend_analystrun").fetchone()[0]
    requirements=db.execute("SELECT id,revision FROM backend_workspacerequirement").fetchall()
    for rid,revision in requirements:
        db.execute("UPDATE backend_workspacerequirement SET revision=revision+1,review_epoch=review_epoch+1 WHERE id=?",(rid,))
        db.execute("""INSERT INTO backend_requirementevent(requirement_id,revision,action,actor,reason,data,created_at)
            VALUES(?,?,'recovery_review_reset','system:recovery',?,'{}',?)""",
            (rid,revision+1,"Restored requirement reviews require fresh human review",now))
    counts["requirement_reviews_reset"]=len(requirements)
    db.execute("DELETE FROM backend_mfarecoverycode")
    db.execute("UPDATE backend_mfadevice SET enabled=0,revision=revision+1,encrypted_secret='',pending_secret='',pending_until=NULL,last_counter=-1")
    for table in ("django_session","backend_accountsession","backend_accountaction"):
        db.execute("DELETE FROM "+table)
    db.execute("UPDATE backend_workspaceinvitation SET revoked_at=COALESCE(revoked_at,?)",(now,))
    db.execute("UPDATE backend_reportdownloadgrant SET revoked_at=COALESCE(revoked_at,?)",(now,))
    db.execute("UPDATE backend_backgroundjob SET status='cancelled',retryable=0,error_code='recovery_reset',lease_token=NULL,lease_until=NULL,finished_at=? WHERE status IN ('queued','running','retry_wait')",(now,))
    db.execute("UPDATE backend_jobattempt SET outcome='cancelled',error_code='recovery_reset',finished_at=? WHERE outcome='running'",(now,))
    db.execute("UPDATE backend_notificationemail SET status='cancelled',last_error='recovery_reset' WHERE status IN ('pending','failed')")
    db.execute("UPDATE backend_notificationpreference SET email_enabled=0")
    db.execute("UPDATE backend_signingkey SET revoked_at=COALESCE(revoked_at,?),revocation_reason=CASE WHEN revoked_at IS NULL THEN 'Recovery requires fresh key enrolment' ELSE revocation_reason END",(now,))
    db.execute("UPDATE backend_signingchallenge SET used_at=COALESCE(used_at,?)",(now,))
    db.execute("UPDATE backend_signinginvitationemail SET status='cancelled',error_code='recovery_reset' WHERE status IN ('pending','failed')")
    db.execute("""INSERT INTO backend_auditsignaturerevocation(signature_id,actor_id,reason,created_at)
        SELECT s.id,NULL,'Recovery requires a new reviewed report and fresh signatures',? FROM backend_auditsignature s
        WHERE NOT EXISTS(SELECT 1 FROM backend_auditsignaturerevocation r WHERE r.signature_id=s.id)""",(now,))
    db.execute("UPDATE backend_privateblob SET state=CASE WHEN state IN ('purging','purged','held','infected') THEN state WHEN purpose IN ('evidence','dpco_deliverable') THEN 'available' ELSE state END,scan_token=NULL,scan_revision=scan_revision+1")
    db.execute("UPDATE backend_auditordeliverable SET content_status='recovery_review' WHERE content_status='available'")
    db.execute("UPDATE backend_cyclepreparation SET status='cancelled',revision=revision+1 WHERE status='proposed'")
    db.execute("""INSERT INTO backend_cyclepreparationevent(preparation_id,revision,action,actor_id,reason,data,created_at)
        SELECT id,revision,'recovery_cancelled',NULL,'Restore requires a fresh reviewed preparation','{}',?
        FROM backend_cyclepreparation WHERE status='cancelled' AND NOT EXISTS
        (SELECT 1 FROM backend_cyclepreparationevent e WHERE e.preparation_id=backend_cyclepreparation.id AND e.revision=backend_cyclepreparation.revision)""",(now,))
    db.execute("UPDATE backend_dpcoemailinvitation SET status='revoked',revision=revision+1 WHERE status!='revoked'")
    db.execute("UPDATE backend_dpcoemaildelivery SET status='cancelled',error_code='recovery_reset' WHERE status IN ('pending','failed')")
    db.execute("UPDATE backend_contentriskobservation SET rules_version='recovery-review-required'")
    db.execute("UPDATE backend_redactedderivative SET approved_by_id=NULL,approved_at=NULL,approval_reason='Recovery requires fresh independent approval'")
    for table in ("backend_recoverybackup","backend_recoverycheck"):
        db.execute(f"UPDATE {table} SET status='failed',error_code='recovery_interrupted',completed_at=? WHERE status='running'",(now,))
    operational = {}
    for event in events:
        values = event["payload"].get("controls",[]) if event["kind"]=="baseline" else [event["payload"]] if event["kind"]=="operation_control" else []
        for value in values:
            key = (value["scope"],value["service"])
            old = operational.get(key)
            if old and old["revision"]==value["revision"] and old["paused"]!=value["paused"]:
                journal.fail("recovery_control_intent_conflict")
            if not old or value["revision"]>=old["revision"]: operational[key]=value
    for (scope,name),value in operational.items():
        current = db.execute("SELECT revision,paused FROM backend_operationalcontrol WHERE scope=? AND service=?",(scope,name)).fetchone()
        if current and current[0]>value["revision"]: continue
        if current and current[0]==value["revision"] and bool(current[1])!=value["paused"]:
            journal.fail("recovery_control_intent_conflict")
        db.execute("INSERT INTO backend_operationalcontrol(scope,service,revision,paused) VALUES(?,?,?,?) ON CONFLICT(scope,service) DO UPDATE SET revision=excluded.revision,paused=excluded.paused",
            (scope,name,value["revision"],value["paused"]))
        db.execute("INSERT OR IGNORE INTO backend_operationalcontrolevent(scope,service,revision,paused,actor,reason,request_id,effects,created_at) VALUES(?,?,?,?,?,?,NULL,?,?)",
            (scope,name,value["revision"],value["paused"],value.get("actor","recovery"),value.get("reason","Recovery incident baseline"),json.dumps(value.get("effects",{})),value.get("created_at",now)))
    counts["operational_controls_reconciled"] = len(operational)
    db.execute("UPDATE backend_workerheartbeat SET state='stopped',current_job_id=NULL,stopped_at=?",(now,))
    db.execute("UPDATE backend_operationalalert SET status='resolved',resolved_at=?",(now,))
    db.execute("UPDATE backend_recoveryanchor SET sequence=?,sha256=? WHERE id=1",(events[-1]["sequence"],events[-1]["sha256"]))
    return counts


def check_backup(identity, prepare=False, reason="Integrity verification", actor="operator"):
    if connection.in_atomic_block:
        journal.fail("recovery_requires_standalone_command")
    backup = models.RecoveryBackup.objects.filter(pk=identity).first()
    if not backup:
        # Authenticate before importing a registry entry after database loss.
        manifest, _, _ = verify_backup(identity)
        backup = models.RecoveryBackup.objects.create(pk=identity,status="ready",reason="Imported recovery artifact",
            actor=actor,manifest_sha256=service.digest(reporting.encoded(manifest)),database_sha256=manifest["database"]["sha256"],
            object_count=sum(o["present"] for o in manifest["objects"]),total_bytes=manifest["database"]["size"]+sum(o["size"] for o in manifest["objects"] if o["present"]))
    row = models.RecoveryCheck.objects.create(backup=backup,mode="prepare" if prepare else "verify",reason=string(reason,"reason",4000),actor=actor)
    try:
        with transaction.atomic():
            manifest, head, events = verify_backup(identity)
            report = dict(backup_id=str(identity),database_integrity="ok",private_objects=sum(o["present"] for o in manifest["objects"]),
                journal=head,live_data_replaced=False)
            if prepare:
                destination = folder("RECOVERY_RESTORE_ROOT",row.pk)
                destination.mkdir(parents=True,exist_ok=False,mode=0o700)
                source = folder("RECOVERY_BACKUP_ROOT",identity)
                # Copy known files only; never use extractall or arbitrary operator-supplied targets.
                copy_verified(source/"database.sqlite3",destination/"database.sqlite3",manifest["database"]["sha256"],manifest["database"]["size"])
                private = destination/"private-documents"
                for obj in manifest["objects"]:
                    if obj["present"]:
                        target = journal.child(private,obj["key"])
                        copy_verified(journal.child(source,obj["key"]),target,obj["sha256"],obj["size"])
                with closing(sqlite3.connect(destination/"database.sqlite3")) as db:
                    db.execute("PRAGMA foreign_keys=ON")
                    with db:
                        report["reconciliation"] = reconcile(db,private,events)
                        integrity(db)
                with db_open(destination/"database.sqlite3") as db:
                    objects = object_inventory(db,private)
                digest, size = journal.file_hash(destination/"database.sqlite3")
                receipt = dict(schema="prepared-restore/1",id=str(row.pk),backup_id=str(identity),
                    database=dict(sha256=digest,size=size),objects=objects,report=report)
                payload_hash = service.digest(reporting.encoded(receipt))
                head = journal.record("restore_prepared",dict(id=str(row.pk),receipt_sha256=payload_hash))
                journal.write_new(destination/"receipt.json",reporting.encoded(dict(receipt=receipt,journal=head)))
                report["journal"] = head
                report["activation_requires"] = "Offline cutover, fresh check_restore and explicit operator-led account/membership recovery."
            row.report,row.status = reporting.freeze(report),"prepared" if prepare else "verified"
    except Exception as exc:
        row.status,row.error_code = "failed",error_code(exc)
        raise
    finally:
        row.completed_at = timezone.now()
        row.save()
    return row


def check_restore(identity):
    roots()
    root = folder("RECOVERY_RESTORE_ROOT",identity)
    data = json.loads(journal.child(root,"receipt.json").read_text(encoding="utf-8"))
    receipt = data["receipt"]
    head, events = journal.read()
    journal.validate_anchor(head, events)
    if head != data["journal"]:
        journal.fail("recovery_candidate_stale")
    if receipt["schema"] != "prepared-restore/1" or receipt["id"] != str(UUID(str(identity))):
        journal.fail("recovery_candidate_identity")
    if not any(e["kind"] == "restore_prepared" and e["payload"] == dict(id=receipt["id"],receipt_sha256=service.digest(reporting.encoded(receipt))) for e in events):
        journal.fail("recovery_candidate_not_attested")
    if journal.file_hash(root/"database.sqlite3") != (receipt["database"]["sha256"],receipt["database"]["size"]):
        journal.fail("recovery_candidate_integrity")
    with db_open(root/"database.sqlite3") as db:
        integrity(db)
        if object_inventory(db,root/"private-documents") != receipt["objects"]:
            journal.fail("recovery_candidate_integrity")
    return dict(id=str(identity),status="verified",journal=head,live_data_replaced=False)


def operator(request):
    verified(request.user)
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionError("Platform operator required; workspace ownership does not grant backup access.")


def backup_data(row):
    return dict(id=str(row.pk),status=row.status,reason=row.reason,actor=row.actor,manifest_sha256=row.manifest_sha256,
        database_sha256=row.database_sha256,object_count=row.object_count,total_bytes=row.total_bytes,
        error_code=row.error_code or None,created_at=row.created_at,completed_at=row.completed_at)


@account_api("GET")
def backups(request):
    operator(request)
    return dict(backups=[backup_data(r) for r in models.RecoveryBackup.objects.order_by("-created_at")[:100]])


@account_api("GET")
def backup_detail(request,bid):
    operator(request)
    row = models.RecoveryBackup.objects.filter(pk=bid).first()
    if not row: raise service.Missing("Backup unavailable")
    return dict(**backup_data(row),checks=list(row.recoverycheck_set.order_by("-created_at").values(
        "id","mode","status","reason","actor","report","error_code","created_at","completed_at")[:100]))


@account_api("GET")
def checks(request,cid):
    operator(request)
    row = models.RecoveryCheck.objects.filter(pk=cid).values("id","backup_id","mode","status","report","error_code","created_at","completed_at").first()
    if not row: raise service.Missing("Recovery check unavailable")
    return row
