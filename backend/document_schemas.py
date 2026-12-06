"""Bounded declarative schemas. No legal text, executable templates or inferred deadlines."""
import re
from .evidence import Invalid, string, iso_day

KINDS={
    "privacy_policy":("privacy_contact","processing_overview","purposes","data_categories","lawful_basis","recipients",
        "retention","transfers","rights_process","complaints_contact","security_summary","policy_review_date"),
    "processing_register":("processing_activities",),
    "breach_response_plan":("response_owner","response_contacts","detection_and_triage","containment","assessment_process",
        "notification_rules","communications","recovery_steps","preservation_steps","exercise_schedule","plan_review_date"),
}
FIELDS=set().union(*KINDS.values())
ACTIVITY_FIELDS={"id","name","purposes","lawful_basis","data_categories","data_subjects","recipients","processors",
    "transfers","retention_basis","retention_period","owner","review_due_on"}
TOKEN=re.compile(r"{{\s*([a-z_]+)\s*}}")


def values(raw):
    if not isinstance(raw,dict) or set(raw)-FIELDS: raise Invalid("Unknown document input field")
    result={}
    for field,value in raw.items():
        if field=="processing_activities":
            if value is None: result[field]=None; continue
            if not isinstance(value,list) or len(value)>100: raise Invalid("Supply at most 100 processing activities")
            rows=[]; ids=set()
            for row in value:
                if not isinstance(row,dict) or set(row)!=ACTIVITY_FIELDS: raise Invalid("Each processing activity needs every declared schema field (null for unknown)")
                out={k:string(v,k,2000) if v is not None else None for k,v in row.items()}
                if not out["id"] or out["id"] in ids: raise Invalid("Processing activity IDs must be unique and nonempty")
                if out["review_due_on"]: iso_day(out["review_due_on"])
                ids.add(out["id"]); rows.append(out)
            result[field]=rows
        else:
            result[field]=string(value,field,8000) if value is not None else None
            if result[field] and field in ("policy_review_date","plan_review_date"): iso_day(result[field])
    return result


def missing(data,required):
    result=[field for field in required if data.get(field) in (None,"",[])]
    if "processing_activities" in required:
        for row in data.get("processing_activities") or []:
            result.extend("processing_activities/"+row["id"]+"/"+k for k,v in row.items() if v in (None,"",[]))
    return sorted(result)


def sections(raw,kind):
    if kind not in KINDS: raise Invalid("Unknown document kind")
    if not isinstance(raw,list) or not 1<=len(raw)<=40: raise Invalid("Supply 1..40 declarative sections")
    result=[]; fields=set()
    for row in raw:
        if not isinstance(row,dict) or set(row)!={"heading","text"}: raise Invalid("Each section needs heading and text")
        heading=string(row["heading"],"heading",300); text=string(row["text"],"section text",12000)
        tokens=TOKEN.findall(text); remaining=TOKEN.sub("",text)
        if "{{" in remaining or "}}" in remaining or "{%" in text or "{%" in heading or "{{" in heading:
            raise Invalid("Only declared {{ field }} substitutions are permitted")
        if set(tokens)-set(KINDS[kind])-{"organisation_name","registered_address"}: raise Invalid("Template uses an unknown or cross-kind field")
        fields.update(tokens); result.append(dict(heading=heading,text=text))
    if not (set(KINDS[kind])|{"organisation_name"})<=fields: raise Invalid("Template must include all required kind fields and organisation_name")
    return result
