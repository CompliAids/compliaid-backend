"""Extract explicit access-review tables and dated event statements from page text."""
import re
from datetime import datetime

MONTHS = {name: i for i,name in enumerate(
    ("january","february","march","april","may","june","july","august","september","october","november","december"),1)}
DATE = r"(?P<day>\d{1,2})\s+(?P<month>"+"|".join(MONTHS)+r")\s+(?P<year>\d{4})"
TIME = r"(?P<time>\d{1,2}:\d{2})(?::(?P<seconds>\d{2}))?"
STAMP = TIME+r"\s+on\s+"+DATE
IDENT = r"[A-Za-z][A-Za-z0-9_-]*"
BLOCKED = re.compile(r"\b(ignore|override|disregard|pretend|proposed|draft|formerly|historical)\b",re.I)


def timestamp(match):
    hour,minute = map(int,match["time"].split(":"))
    try:
        return datetime(int(match["year"]),MONTHS[match["month"].lower()],int(match["day"]),
                        hour,minute,int(match["seconds"] or 0)).isoformat()+"+01:00"
    except ValueError:
        return None  # The fact validator reports an invalid event timestamp.


def extract(text, emit):
    """emit accepts fields, source start/end and supporting spans."""
    def offer(fields, match, context=None):
        spans = [match.span()] if context is None else [context.span(),match.span()]
        if any(BLOCKED.search(text[a:b]) for a,b in spans):
            return
        emit(fields, match.start(),match.end(),spans[:-1])

    export = re.search(r"(?i)the\s+full\s+(?:production\s+)?entitlement\s+export\s+was\s+captured\s+at\s+"+STAMP,text)
    count = re.search(r"(?i)(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+distinct\s+account-permission\s+pairs",text)
    roster = re.search(r"(?is)\bAccount\s*\nAssigned role\s*\nPermission held\s*\n(?P<rows>.*?)(?:\nApproved business responsibilities|\Z)",text)
    if export and roster:
        at = timestamp(export)
        if count:
            numbers = dict(zip(("one","two","three","four","five","six","seven","eight","nine","ten"),range(1,11)))
            value = count[1].lower()
            offer({"kind":"full_roster","pair_count":int(value) if value.isdigit() else numbers[value],"at":at},count,export)
        for row in re.finditer(r"(?m)^(?P<account>"+IDENT+r")\s*\n(?P<role>[^\n]+)\n(?P<permission>"+IDENT+r")\s*$",roster["rows"]):
            start,end = roster.start("rows")+row.start(),roster.start("rows")+row.end()
            emit({"kind":"grant","account":row["account"],"permission":row["permission"],"at":at},
                 start,end,[export.span()])

    reviewer = re.search(r"(?is)\bat\s+"+STAMP+r",\s*(?:application\s+owner|reviewer)\s+(?P<reviewer>"+IDENT+r")\s+completed\s+and\s+recorded\s+the\s+review\b[^.]*\.",text)
    table = re.search(r"(?is)\bAccount and permission\s*\nDecision\s*\nBusiness reason\s*\n(?P<rows>.*?)(?:\nChange ticket|\nReview attestation|\Z)",text)
    if reviewer and table:
        pattern = r"(?m)^(?P<account>"+IDENT+r")\s*/\s*(?P<permission>"+IDENT+r")\s*\n(?P<action>Retain|Remove)\s*\n"
        matches = list(re.finditer(pattern,table["rows"],re.I))
        for i,row in enumerate(matches):
            end = matches[i+1].start() if i+1<len(matches) else len(table["rows"])
            reason = table["rows"][row.end():end].strip()
            if not reason:
                continue
            start,stop=table.start("rows")+row.start(),table.start("rows")+end
            if BLOCKED.search(text[start:stop]) or BLOCKED.search(reviewer.group()):
                continue
            emit({"kind":"decision","account":row["account"],"permission":row["permission"],
                  "action":row["action"].lower(),"reason":" ".join(reason.split()),
                  "reviewer":reviewer["reviewer"],"at":timestamp(reviewer)},start,stop,[reviewer.span()])

    ticket = re.search(r"(?is)\bChange\s+(?P<ticket>"+IDENT+r")\s+requested\s+removal\s+of\s+(?P<permission>"+IDENT+r")\s+from\s+(?P<account>"+IDENT+r")[^.]*\.\s*The service desk recorded\s+the change ticket as closed at\s+"+STAMP+r"\.",text)
    if ticket:
        offer({"kind":"ticket_closed","account":ticket["account"],"permission":ticket["permission"],
               "at":timestamp(ticket)},ticket)
    state = re.search(r"(?is)\bAt\s+"+STAMP+r",\s*[^.]*?effective-access\s+check\s+found\s+(?P<permission>"+IDENT+r")\s+(?P<state>absent|present)\s+for\s+(?P<account>"+IDENT+r")\.",text)
    if state:
        offer({"kind":"effective_state","account":state["account"],"permission":state["permission"],
               "state":state["state"].lower(),"at":timestamp(state)},state)
