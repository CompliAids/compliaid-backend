import json
import os
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help="Check production security configuration without printing secrets."

    def add_arguments(self,parser): parser.add_argument("--production",action="store_true")

    def handle(self,**options):
        issues=[]
        try: Fernet(settings.MFA_ENCRYPTION_KEY.encode())
        except (ValueError,AttributeError): issues.append("mfa_key_missing_or_invalid")
        if options["production"]:
            required={"production_mode":settings.SECURITY_PRODUCTION,"debug_disabled":not settings.DEBUG,
                "local_access_disabled":not settings.LOCAL_DEV,"secure_session_cookie":settings.SESSION_COOKIE_SECURE,
                "secure_csrf_cookie":settings.CSRF_COOKIE_SECURE,"https_redirect":settings.SECURE_SSL_REDIRECT,
                "hsts_enabled":settings.SECURE_HSTS_SECONDS>0,"reauth_enforced":settings.SECURITY_ENFORCE_REAUTH,
                "privileged_mfa_required":settings.SECURITY_REQUIRE_PRIVILEGED_MFA,
                "explicit_django_secret":bool(os.environ.get("DJANGO_SECRET_KEY")),
                "django_secret_strength":len(settings.SECRET_KEY)>=50 and len(set(settings.SECRET_KEY))>=5,
                "explicit_mfa_key":bool(os.environ.get("MFA_ENCRYPTION_KEY")),
                "production_hosts":bool(settings.ALLOWED_HOSTS) and not any(h in ("*","localhost","127.0.0.1","[::1]") for h in settings.ALLOWED_HOSTS)}
            issues.extend(name for name,valid in required.items() if not valid)
        self.stdout.write(json.dumps(dict(valid=not issues,mode="production" if options["production"] else "development",issues=issues)))
        if issues: raise CommandError("Security configuration requires attention.")
