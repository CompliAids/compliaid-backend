"""Versioned company and licence records with human verification."""
from datetime import date

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.forms.models import model_to_dict
from django.utils import timezone

from . import models, service
from .views import api, document
from .evidence import Invalid, iso_day, string

PROFILE_FIELDS = ("legal_name","registration_number","country","registered_address","business_activities",
                  "contact_name","contact_email","representative_authority")
LICENCE_FIELDS = ("issuer","licence_class","identifier","activities","valid_from","valid_until")


class ProfileForm(forms.ModelForm):
    class Meta:
        model = models.CompanyProfile
        fields = PROFILE_FIELDS


class LicenceForm(forms.ModelForm):
    class Meta:
        model = models.LicenceVersion
        fields = LICENCE_FIELDS
        widgets = {name: forms.DateInput(attrs={"type":"date"}) for name in ("valid_from","valid_until")}

    def clean(self):
        data = super().clean()
        if data.get("valid_until") and data.get("valid_from") and data["valid_until"] < data["valid_from"]:
            self.add_error("valid_until","Licence expiry must follow its start date.")
        return data


def organisation(user, oid):
    item = models.Organisation.objects.filter(pk=oid,workspace=user["workspace"]).first()
    if item is None:
        raise service.Missing("Organisation unavailable")
    return item


def current(record):
    relation = record.profiles if isinstance(record,models.Organisation) else record.versions
    return relation.order_by("-revision").first()


def event(user, resource, action):
    models.AccessEvent.objects.create(workspace=user["workspace"],actor=user["actor"],
                                     resource=str(resource),operation=action)


def revise(user, record, data, base):
    latest = current(record)
    if base != (latest.revision if latest else 0) or type(base) is not int:
        raise service.Conflict("Record revision changed. Refresh before saving.")
    profile = isinstance(record,models.Organisation)
    form = (ProfileForm if profile else LicenceForm)(data)
    if not form.is_valid():
        raise Invalid("; ".join(f"{key}: {', '.join(errors)}" for key,errors in form.errors.items()))
    version = form.save(commit=False)
    if profile:
        version.organisation = record
    else:
        version.licence = record
    version.revision = base+1
    version.created_by = user["actor"]
    version.save()
    event(user,record.pk,"profile_revision" if profile else "licence_revision")
    return version


def decision(version):
    return models.VerificationDecision.objects.filter(**(
        {"profile":version} if isinstance(version,models.CompanyProfile) else {"licence_version":version})).first()


def serialise(version):
    profile = isinstance(version,models.CompanyProfile)
    fields = PROFILE_FIELDS if profile else LICENCE_FIELDS
    result = model_to_dict(version, fields=fields)
    review = decision(version)
    result.update(version_id=version.pk,revision=version.revision,created_by=version.created_by,created_at=version.created_at,
                  submitted_at=version.submitted_at,status=review.outcome if review else
                  ("under_review" if version.submitted_at else "draft"),verification=None)
    if review:
        result["verification"] = dict(outcome=review.outcome,reason=review.reason,sources=review.sources,
                                      reviewer=review.reviewer,reviewed_at=review.created_at)
    if not profile:
        result.update(applicability="confirm by licence",legal_review="pending")
        result["expired_as_of_today"] = bool(version.valid_until and version.valid_until < timezone.localdate())
    return result


def sources(raw):
    if not isinstance(raw,list) or len(raw)>20:
        raise Invalid("Supply up to 20 verification source records.")
    result = []
    for row in raw:
        if not isinstance(row,dict):
            raise Invalid("Each source needs url, description and checked_on.")
        try:
            url = forms.URLField(validators=[URLValidator(schemes=["https"])]).clean(row.get("url"))
        except ValidationError as exc:
            raise Invalid("Verification sources require a valid HTTPS URL.") from exc
        checked = iso_day(row.get("checked_on"))
        if date.fromisoformat(checked)>timezone.localdate():
            raise Invalid("The source check date cannot be in the future.")
        result.append(dict(url=url,description=string(row.get("description"),"source description",2000),checked_on=checked))
    return result


def transition(user, record, action, data):
    version = current(record)
    if type(data.get("revision")) is not int or data["revision"] != version.revision:
        raise service.Conflict("Record revision changed. Refresh before continuing.")
    review = decision(version)
    if action == "submit":
        if review:
            raise service.Conflict("This version was already reviewed. Save a new revision to resubmit.")
        if version.submitted_at is None:
            version.submitted_at = timezone.now()
            version.save(update_fields=["submitted_at"])
            event(user,record.pk,"submitted_for_verification")
    else:
        service.require_reviewer(user)
        if version.submitted_at is None or review:
            raise service.Conflict("Only an unreviewed submitted revision can receive a decision.")
        outcome = data.get("outcome")
        if outcome not in ("verified","returned","rejected"):
            raise Invalid("Choose verified, returned or rejected.")
        reason = string(data.get("reason"),"decision reason",4000)
        refs = sources(data.get("sources",[]))
        if outcome == "verified" and not refs:
            raise Invalid("A verified decision needs the sources the reviewer actually checked.")
        models.VerificationDecision.objects.create(
            **({"profile":version} if isinstance(version,models.CompanyProfile) else {"licence_version":version}),
            outcome=outcome,reason=reason,sources=refs,reviewer=user["actor"])
        event(user,record.pk,"verification_"+outcome)
    return serialise(version)


def company_summary(item):
    return {"id":str(item.pk),"created_at":item.created_at,"profile":serialise(current(item))}


@api("GET","POST")
def collection(request):
    if request.method == "GET":
        return [company_summary(item) for item in models.Organisation.objects.filter(
            workspace=request.principal["workspace"]).order_by("created_at","id")]
    data = document(request)
    item = models.Organisation.objects.create(workspace=request.principal["workspace"],created_by=request.principal["actor"])
    revise(request.principal,item,data,0)
    return company_summary(item)


@api("GET","PUT")
def company(request, oid):
    item = organisation(request.principal,oid)
    if request.method == "PUT":
        data = document(request)
        revise(request.principal,item,data,data.get("base_revision"))
    return company_summary(item)


@api("GET")
def profile_history(request, oid):
    item = organisation(request.principal,oid)
    return [serialise(v) for v in item.profiles.order_by("revision")]


@api("POST")
def profile_transition(request, oid, action):
    return transition(request.principal,organisation(request.principal,oid),action,document(request))


@api("GET","POST")
def licences(request, oid):
    item = organisation(request.principal,oid)
    if request.method == "POST":
        record = models.LicenceRecord.objects.create(organisation=item,created_by=request.principal["actor"])
        revise(request.principal,record,document(request),0)
        return {"id":str(record.pk),"version":serialise(current(record))}
    return [{"id":str(record.pk),"version":serialise(current(record))} for record in item.licences.order_by("created_at","id")]


def licence_record(user, oid, lid):
    item = organisation(user,oid)
    record = item.licences.filter(pk=lid).first()
    if record is None:
        raise service.Missing("Licence unavailable")
    return record


@api("GET","PUT")
def licence(request, oid, lid):
    record = licence_record(request.principal,oid,lid)
    if request.method == "PUT":
        data = document(request)
        revise(request.principal,record,data,data.get("base_revision"))
    return {"id":str(record.pk),"version":serialise(current(record))}


@api("GET")
def licence_history(request, oid, lid):
    record = licence_record(request.principal,oid,lid)
    return [serialise(v) for v in record.versions.order_by("revision")]


@api("POST")
def licence_transition(request, oid, lid, action):
    return transition(request.principal,licence_record(request.principal,oid,lid),action,document(request))
