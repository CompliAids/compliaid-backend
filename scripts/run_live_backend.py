r"""Launch a disposable REAL Django API/worker for local acceptance; never touches the default DB.

Usage: .venv\Scripts\python scripts/run_live_backend.py --directory var/platform-live-<unique>
Uses the normal private storage and extraction pipeline without an authentication bypass.
Mail is captured on disk, never sent. Keep this loopback-only development harness out of production.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--resume", action="store_true", help="Resume this harness's existing isolated DB without resetting records or quotas")
    parser.add_argument("--enable-local-ai", action="store_true", help="Explicitly enable the already-configured local analyst for fictional acceptance tests")
    args = parser.parse_args()
    directory = (ROOT / args.directory).resolve()
    if not directory.is_relative_to(ROOT / "var") or directory == ROOT / "var":
        parser.error("Use a new subdirectory inside the repository var directory")
    if not 1024 <= args.port <= 65535:
        parser.error("Use a port from 1024 to 65535")
    previous = {}
    if args.resume:
        previous = json.loads((directory / "run.json").read_text(encoding="utf-8"))
        if Path(previous["database"]).resolve() != directory / "acceptance.sqlite3" or not (directory / "acceptance.sqlite3").is_file():
            parser.error("Resume requires this harness's exact existing database")
    else:
        directory.mkdir(parents=True, exist_ok=False)
        (directory / "mail").mkdir()
    env = os.environ.copy()
    # This is a development harness, not an override of production safeguards.
    if env.get("COMPLIANCE_ENV", "development") != "development":
        parser.error("Run only in a development environment")
    env.update(COMPLIANCE_DB=str(directory / "acceptance.sqlite3"),
               PRIVATE_DOCUMENT_ROOT=str(directory / "documents"),
               RECOVERY_JOURNAL_ROOT=str(directory / "journal"),
               RECOVERY_BACKUP_ROOT=str(directory / "backups"),
               RECOVERY_RESTORE_ROOT=str(directory / "restores"),
               DJANGO_EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend",
               COMPLIANCE_LIVE_MAIL_DIR=str(directory / "mail"),
               COMPLIANCE_LIVE_RUN_ID=previous.get("run_id") or uuid4().hex,
               DJANGO_SETTINGS_MODULE="tests.live_settings",
               DJANGO_CSRF_TRUSTED_ORIGINS="http://127.0.0.1:3100,http://127.0.0.1:3000",
               COMPLIANCE_FRONTEND_ORIGIN="http://127.0.0.1:3100",
               ANALYST_ENABLED="1" if args.enable_local_ai else "0")

    (directory / "run.json").write_text(json.dumps({
        "backend": f"http://127.0.0.1:{args.port}", "frontend": "http://127.0.0.1:3100",
        "database": env["COMPLIANCE_DB"], "mail_directory": env["COMPLIANCE_LIVE_MAIL_DIR"],

        "run_id": env["COMPLIANCE_LIVE_RUN_ID"],
        "ai_enabled": args.enable_local_ai,
        "ai_provider": env.get("ANALYST_PROVIDER") if args.enable_local_ai else None,
    }, indent=2), encoding="utf-8")
    processes = []
    logs = []
    try:
        commands = [["migrate", "--noinput"]]
        if not args.resume:
            commands.append(["library", "import"])
        for command in commands:
            subprocess.run([sys.executable, "manage.py", *command], cwd=ROOT, env=env, check=True)
        for name, command in (("api", ["runserver", f"127.0.0.1:{args.port}", "--noreload"]),
                              ("worker", ["process_jobs", "--watch", "--poll-seconds", "1", "--lease-seconds", "600"])):
            log = (directory / f"{name}.log").open("w", encoding="utf-8")
            logs.append(log)
            processes.append(subprocess.Popen([sys.executable, "manage.py", *command],
                             cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT))
        print(f"Disposable API and worker started. Receipts: {directory}", flush=True)
        # Monitor both; a dead worker must not leave an apparently healthy harness running.
        while True:
            for process in processes:
                try:
                    code = process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    continue
                raise RuntimeError(f"Acceptance child exited ({code}); inspect its log")
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()


if __name__ == "__main__":
    main()
