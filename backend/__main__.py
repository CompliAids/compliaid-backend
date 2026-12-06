"""Compatibility entry point for existing local scripts; all commands run in Django."""
import argparse
import os
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(prog="python -m backend")
    parser.add_argument("--db")
    parser.add_argument("command", choices=["serve", "import-library", "ocr-library", "search",
                                            "record-revision", "grant", "revoke"])
    args, rest = parser.parse_known_args()
    env = os.environ.copy()
    if args.db:
        env["COMPLIANCE_DB"] = str(Path(args.db).resolve())
    python = sys.executable
    from importlib.util import find_spec
    if find_spec("django") is None:
        local = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not local.exists():
            parser.error("Install backend/requirements.txt into the project virtual environment first.")
        python = str(local)
    manage = [python, str(root / "manage.py")]
    subprocess.run(manage + ["migrate", "--noinput", "--verbosity", "0"], env=env, check=True)
    if args.command == "serve":
        serve = argparse.ArgumentParser()
        serve.add_argument("--port", type=int, default=8765)
        serve.add_argument("--require-token", action="store_true")
        options = serve.parse_args(rest)
        if options.require_token:
            env["COMPLIANCE_REQUIRE_TOKEN"] = "1"
        command = ["runserver", f"127.0.0.1:{options.port}", "--noreload"]
    else:
        action = {"import-library": "import", "ocr-library": "ocr"}.get(args.command, args.command)
        command = ["library", action, *rest]
    return subprocess.call(manage + command, env=env)


if __name__ == "__main__":
    sys.exit(main())
