"""Check production settings with ephemeral fictional secrets; does not deploy or validate TLS."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
env = os.environ.copy()
env.update(DJANGO_SETTINGS_MODULE="config.settings", COMPLIANCE_ENV="production", DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
           MFA_ENCRYPTION_KEY=Fernet.generate_key().decode(), DJANGO_ALLOWED_HOSTS="app.example.test",
           DJANGO_CSRF_TRUSTED_ORIGINS="https://app.example.test", COMPLIANCE_FRONTEND_ORIGIN="https://app.example.test",
           DJANGO_COOKIE_SECURE="1", COMPLIANCE_PROXY_ENABLED="0")
results = []
for command in (["check", "--deploy"], ["check_security_config", "--production"]):
    result = subprocess.run([sys.executable, "manage.py", *command], cwd=ROOT, env=env, capture_output=True, text=True)
    results.append(dict(command="python manage.py " + " ".join(command), exit_code=result.returncode,
                        stdout=result.stdout, stderr=result.stderr))
receipt = dict(scope="Synthetic production-setting validation only; fictional origin and ephemeral keys; no deployment", checks=results)
(ROOT / "var/platform-production-checks.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
for result in results:
    print(result["command"], "exit", result["exit_code"])
    print(result["stdout"], result["stderr"])
sys.exit(1 if any(result["exit_code"] for result in results) else 0)
