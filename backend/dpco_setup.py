"""Email-bound, single-use setup proof; engagement scope still needs acceptance."""
import secrets
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import JsonResponse
from django.db import IntegrityError
from django.utils import timezone
from . import accounts, models, service, mfa
from .accounts import account_api
from .evidence import Invalid, string
from .views import document
from .proxy import client_ip


def issue(invitation):
    raw = secrets.token_urlsafe(32)
    models.DPCOInvitationSetup.objects.filter(invitation=invitation, used_at=None).update(used_at=timezone.now())
    models.DPCOInvitationSetup.objects.create(digest=service.digest(raw.encode()), invitation=invitation,
        expires_at=min(invitation.expires_at, timezone.now()+timedelta(days=1)))
    return raw


@account_api("POST", public=True)
def setup(request):
    body=document(request)
    address=accounts.email(body.get("email"))
    if accounts.throttled("dpco-setup-ip:"+client_ip(request),20) or accounts.throttled("dpco-setup-email:"+address,10):
        return JsonResponse({"error":"Too many attempts. Try again in 15 minutes."},status=429)
    try:
        return complete(request,body,address)
    except Invalid as exc:
        return JsonResponse({"error":str(exc)},status=400)
    except service.Conflict as exc:
        return JsonResponse({"error":str(exc)},status=409)
    except IntegrityError:
        return JsonResponse({"error":"Account setup changed. Sign in or request a new invitation."},status=409)


def complete(request,body,address):
    code=string(body.get("code"),"invitation code",200)
    with transaction.atomic():
        proof=models.DPCOInvitationSetup.objects.select_for_update().select_related("invitation").filter(digest=service.digest(code.encode()),invitation__email=address,used_at=None,expires_at__gt=timezone.now()).first()
        if not proof: raise Invalid("Invalid or expired invitation code. Request a new invitation from the company.")
        from .email_engagements import authority
        authority(proof.invitation)
        User=get_user_model()
        if User.objects.filter(username=address).exists():
            raise Invalid("An account already exists for this email. Sign in with your existing password or use password recovery.")
        if body.get("password") != body.get("confirm_password"): raise Invalid("Passwords must match.")
        user=User(username=address,email=address)
        user.set_password(accounts.password(body.get("password"),user))
        user.save()
        models.AccountProfile.objects.create(user=user,email_verified=True,account_type="external_dpco")
        proof.used_at=timezone.now();proof.save(update_fields=["used_at"])
        invitation_id=str(proof.invitation_id)
    mfa.establish(request,user)
    return dict(**accounts.user_data(user),invitation_id=invitation_id)
