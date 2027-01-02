"""Bounded backup/restore drill for the disposable live harness only; never cuts over."""
import argparse
import io
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    args = parser.parse_args()
    directory = Path(args.directory).resolve()
    if not directory.is_relative_to(ROOT / "var") or directory == ROOT / "var":
        parser.error("Use the existing disposable live harness directory")
    manifest = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    if Path(manifest["database"]).resolve() != directory / "acceptance.sqlite3":
        parser.error("Unexpected database target")
    os.environ.update(DJANGO_SETTINGS_MODULE="tests.live_settings", COMPLIANCE_DB=manifest["database"],
        PRIVATE_DOCUMENT_ROOT=str(directory / "documents"), RECOVERY_JOURNAL_ROOT=str(directory / "journal"),
        RECOVERY_BACKUP_ROOT=str(directory / "backups"), RECOVERY_RESTORE_ROOT=str(directory / "restores"),
        DJANGO_EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend", COMPLIANCE_LIVE_MAIL_DIR=str(directory / "mail"),
        COMPLIANCE_LIVE_RUN_ID=manifest["run_id"])
    import django
    django.setup()
    from django.core.management import call_command

    def run(name, *values):
        out = io.StringIO()
        call_command(name, *values, stdout=out)
        return json.loads(out.getvalue())

    results = {"checkpoint": run("recovery_checkpoint")}
    results["backup"] = run("backup_platform", "--reason", "Fictional disposable acceptance backup")
    results["integrity"] = run("check_backup", results["backup"]["id"])
    results["candidate"] = run("prepare_restore", results["backup"]["id"], "--reason", "Fictional isolated recovery drill; no cutover")
    results["restore"] = run("check_restore", results["candidate"]["id"])
    (directory / "recovery-drill.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    if results["backup"]["status"] != "ready" or results["integrity"]["status"] != "verified" or results["candidate"]["status"] != "prepared" or results["restore"]["status"] != "verified":
        raise RuntimeError("Recovery acceptance failed; inspect the receipt")
    print("VERIFIED: disposable backup, integrity check, isolated restore candidate and restore verification; no cutover")


if __name__ == "__main__":
    main()
