"""Only the explicit disposable live harness imports these mail-capture settings."""
import os
from pathlib import Path
from config.settings import *  # noqa: F403
from django.core.servers.basehttp import WSGIServer

_mail = os.environ.get("COMPLIANCE_LIVE_MAIL_DIR")
if not _mail or not os.environ.get("COMPLIANCE_DB"):
    raise RuntimeError("Use scripts/run_live_backend.py with a new isolated directory")
EMAIL_FILE_PATH = str(Path(_mail).resolve())
if EMAIL_BACKEND != "django.core.mail.backends.filebased.EmailBackend":  # noqa: F405
    raise RuntimeError("The live harness must capture mail locally")

_run_id = os.environ.get("COMPLIANCE_LIVE_RUN_ID")
if not _run_id:
    raise RuntimeError("The live harness must identify its isolated run")

# The dashboard opens more than ten API connections at once. Windows can refuse
# bursts against runserver's default backlog even while the API remains healthy.
# This change is restricted to the explicit loopback acceptance harness.
WSGIServer.request_queue_size = 128


class RunMarkerMiddleware:
    """Non-authorizing marker to stop the driver targeting a stale/production rewrite."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["X-CompliAid-Acceptance-Run"] = _run_id
        return response


MIDDLEWARE = ["tests.live_settings.RunMarkerMiddleware", *MIDDLEWARE]  # noqa: F405
