"""Settings for the local Django compliance backend."""
import os
from pathlib import Path
from secrets import token_urlsafe
from cryptography.fernet import Fernet
from .security_config import trusted_networks, csrf_origins, bounded_integer, clamd_endpoint

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIT_PDF_FONT_PATH = os.environ.get('AUDIT_PDF_FONT_PATH','')
(BASE_DIR / "var").mkdir(exist_ok=True)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
SECURITY_PRODUCTION = os.environ.get("COMPLIANCE_ENV","development") == "production"
if not SECRET_KEY:
    if SECURITY_PRODUCTION:
        raise RuntimeError("Set DJANGO_SECRET_KEY for production.")
    secret_file = BASE_DIR / "var" / "development-secret"
    try:
        with secret_file.open("x") as handle:
            handle.write(token_urlsafe(48))
    except FileExistsError:
        pass
    SECRET_KEY = secret_file.read_text()
DEBUG = False
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS","127.0.0.1,localhost,[::1]").split(",") if h.strip()]
if "COMPLIANCE_REQUIRE_TOKEN" in os.environ:
    raise RuntimeError("COMPLIANCE_REQUIRE_TOKEN is retired; use authenticated account sessions.")
if os.environ.get("COMPLIANCE_AUTH_REQUIRED", "1") != "1":
    raise RuntimeError("Anonymous development access is removed; use authenticated account sessions.")
LOCAL_DEV = False  # Compatibility flag for old development views; never an authentication grant.
INSTALLED_APPS = ["django.contrib.contenttypes", "django.contrib.auth", "django.contrib.sessions", "backend"]
proxy_flag = os.environ.get("COMPLIANCE_PROXY_ENABLED", "0")
if proxy_flag not in ("0", "1"):
    raise RuntimeError("COMPLIANCE_PROXY_ENABLED must be 0 or 1.")
TRUSTED_PROXY_ENABLED = proxy_flag == "1"
TRUSTED_PROXY_NETWORKS = trusted_networks(os.environ.get("COMPLIANCE_TRUSTED_PROXIES", ""), TRUSTED_PROXY_ENABLED)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if TRUSTED_PROXY_ENABLED else None
USE_X_FORWARDED_HOST = False
CSRF_TRUSTED_ORIGINS = csrf_origins(os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", ""), SECURITY_PRODUCTION)
MIDDLEWARE = ["backend.proxy.TrustedProxyMiddleware", "backend.operational_middleware.RequestLogMiddleware", "django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
              "django.contrib.auth.middleware.AuthenticationMiddleware", "backend.security_middleware.SecurityMiddleware", "backend.middleware.WorkspaceMiddleware"]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("COMPLIANCE_DB") or BASE_DIR / "var" / "compliance.sqlite3",
        "OPTIONS": {"timeout": 30, "transaction_mode": "IMMEDIATE"},
    }
}
USE_TZ = True
TIME_ZONE = "Africa/Lagos"
STATIC_URL = "/static/"
PRIVATE_DOCUMENT_ROOT = Path(os.environ.get("PRIVATE_DOCUMENT_ROOT") or BASE_DIR / "var" / "private-documents")
PRIVATE_STORAGE_DEFAULT = "local"
PRIVATE_STORAGE_BACKENDS = {"local": "backend.storage_backends.LocalPrivateStorage"}
RECOVERY_BACKUP_ROOT = Path(os.environ.get("RECOVERY_BACKUP_ROOT") or BASE_DIR / "var" / "recovery-backups")
RECOVERY_JOURNAL_ROOT = Path(os.environ.get("RECOVERY_JOURNAL_ROOT") or BASE_DIR / "var" / "recovery-journal")
RECOVERY_RESTORE_ROOT = Path(os.environ.get("RECOVERY_RESTORE_ROOT") or BASE_DIR / "var" / "recovery-staging")
MONITOR_WORKER_SECONDS = int(os.environ.get("MONITOR_WORKER_SECONDS","90"))
MONITOR_QUEUE_SECONDS = int(os.environ.get("MONITOR_QUEUE_SECONDS","300"))
MONITOR_BACKUP_HOURS = int(os.environ.get("MONITOR_BACKUP_HOURS","24"))
MONITOR_RECOVERY_DAYS = int(os.environ.get("MONITOR_RECOVERY_DAYS","7"))
MONITOR_MIN_FREE_BYTES = int(os.environ.get("MONITOR_MIN_FREE_BYTES",str(100*1024*1024)))
MONITOR_ERROR_THRESHOLD = int(os.environ.get("MONITOR_ERROR_THRESHOLD","5"))
MONITOR_SCANNER_TIMEOUT = bounded_integer("MONITOR_SCANNER_TIMEOUT",os.environ.get("MONITOR_SCANNER_TIMEOUT","5"),60)
LOGGING = {"version":1,"disable_existing_loggers":False,
    "handlers":{"operations":{"class":"logging.StreamHandler"}},
    "loggers":{"compliance.operations":{"handlers":["operations"],"level":"INFO","propagate":False}}}
DOCUMENT_SCANNER = os.environ.get("DOCUMENT_SCANNER", "backend.scanning.ClamAVScanner")
DOCUMENT_OCR_EXECUTABLE = os.environ.get("DOCUMENT_OCR_EXECUTABLE", "")
CLAMSCAN_PATH = os.environ.get("CLAMSCAN_PATH", "clamscan")
DOCUMENT_SCAN_TIMEOUT = bounded_integer("DOCUMENT_SCAN_TIMEOUT",os.environ.get("DOCUMENT_SCAN_TIMEOUT", "120"),600)
CLAMSCAN_HEALTH_TIMEOUT = bounded_integer("CLAMSCAN_HEALTH_TIMEOUT",os.environ.get("CLAMSCAN_HEALTH_TIMEOUT","90"),600)
CLAMSCAN_HEALTH_CACHE_SECONDS = bounded_integer("CLAMSCAN_HEALTH_CACHE_SECONDS",os.environ.get("CLAMSCAN_HEALTH_CACHE_SECONDS","15"),60)
CLAMD_CONNECT_TIMEOUT = bounded_integer("CLAMD_CONNECT_TIMEOUT",os.environ.get("CLAMD_CONNECT_TIMEOUT","3"),30)
CLAMD_PORT = bounded_integer("CLAMD_PORT",os.environ.get("CLAMD_PORT","3310"),65535)
CLAMD_HOST,CLAMD_SOCKET = clamd_endpoint(os.environ.get("CLAMD_HOST","127.0.0.1"),os.environ.get("CLAMD_SOCKET",""))
AUTH_PASSWORD_VALIDATORS = [
    {"NAME":"django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME":"django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME":"django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME":"django.contrib.auth.password_validation.NumericPasswordValidator"},
]
EMAIL_BACKEND = os.environ.get("DJANGO_EMAIL_BACKEND","django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL","noreply@localhost")
COMPLIANCE_FRONTEND_ORIGIN = os.environ.get("COMPLIANCE_FRONTEND_ORIGIN", "" if SECURITY_PRODUCTION else "http://127.0.0.1:3000")
EMAIL_TIMEOUT = int(os.environ.get("DJANGO_EMAIL_TIMEOUT", "15"))
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 43200
SESSION_COOKIE_SECURE = os.environ.get("DJANGO_COOKIE_SECURE","1" if SECURITY_PRODUCTION else "0") == "1"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURITY_ENFORCE_REAUTH = True
SECURITY_REQUIRE_PRIVILEGED_MFA = SECURITY_PRODUCTION
SECURITY_REAUTH_SECONDS = 600
SECURITY_MFA_WINDOW_SECONDS = 300
SECURITY_API_LIMITS = {"uploads":(20,3600),"assessments":(60,3600),"exports":(10,3600),"downloads":(120,3600),"auth":(60,900),"factor":(5,300)}
MFA_ENCRYPTION_KEY = os.environ.get("MFA_ENCRYPTION_KEY","")
if not MFA_ENCRYPTION_KEY and not SECURITY_PRODUCTION:
    mfa_key_file = BASE_DIR / "var" / "development-mfa-key"
    try:
        with mfa_key_file.open("xb") as handle:
            handle.write(Fernet.generate_key())
        mfa_key_file.chmod(0o600)
    except FileExistsError:
        pass
    MFA_ENCRYPTION_KEY = mfa_key_file.read_text().strip()
if SECURITY_PRODUCTION:
    try:
        Fernet(MFA_ENCRYPTION_KEY.encode())
    except (ValueError, TypeError):
        raise RuntimeError("Set a valid MFA_ENCRYPTION_KEY for production.") from None
SECURE_SSL_REDIRECT = SECURITY_PRODUCTION
SECURE_HSTS_SECONDS = 31536000 if SECURITY_PRODUCTION else 0
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
CSRF_FAILURE_VIEW = "backend.accounts.csrf_failure"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.csrf"]},
}]

# Local, self-hosted analyst. No external provider or model download is automatic.
ANALYST_ENABLED = os.environ.get("ANALYST_ENABLED","0") == "1"
ANALYST_OLLAMA_URL = os.environ.get("ANALYST_OLLAMA_URL","http://127.0.0.1:11434")
ANALYST_MODEL = os.environ.get("ANALYST_MODEL","qwen3:1.7b")
ANALYST_TIMEOUT_SECONDS = min(300,max(5,int(os.environ.get("ANALYST_TIMEOUT_SECONDS","60"))))
ANALYST_CONTEXT_TOKENS = min(8192,max(2048,int(os.environ.get("ANALYST_CONTEXT_TOKENS","4096"))))
ANALYST_OUTPUT_TOKENS = min(1200,max(256,int(os.environ.get("ANALYST_OUTPUT_TOKENS","768"))))
