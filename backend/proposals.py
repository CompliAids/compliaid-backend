"""Conservative C08 proposals from extracted text. Proposals always require review."""
import json
import re
from . import access_records

VERSION = "c08-text/2"
CADENCE = re.compile(r"\b(quarterly|monthly|annually|yearly|every\s+quarter|every\s+month|every\s+year)\b", re.I)
ACCESS = re.compile(r"\b(access|permissions?|entitlements?)\b", re.I)
REVIEW = re.compile(r"\b(review\w*|recertif\w*)\b", re.I)
UNSAFE = re.compile(
    r"\b(no|not|never|without|formerly|previously|historical|draft|proposed|example|sample|"
    r"recommend\w*|suggest\w*|discontinued|superseded|obsolete|cancelled|canceled)\b|"
    r"\b(mark|ignore|omit|override|disregard)\b", re.I)
PERIODS = {"quarterly": "quarterly", "monthly": "monthly", "annually": "annually", "yearly": "annually",
           "every quarter": "quarterly", "every month": "monthly", "every year": "annually"}
LICENCE = re.compile(r"\b(commercial bank|merchant bank|non-interest bank|payment service bank|"
                     r"payment solution service provider)\s+licen[cs]e\b", re.I)


def source_text(body):
    try:
        row = json.loads(body)
    except (ValueError, RecursionError):
        return body
    if isinstance(row, dict):
        return row.get("text", "") if isinstance(row.get("text"), str) else ""
    return body


def prose(body, case, version, locator):
    if case.get("control", "C08") != "C08":
        # New controls use typed imports or reviewer transcriptions, never C08 heuristics.
        return []
    text = source_text(body)
    results = []
    # PDF line wrapping is whitespace within a sentence; retain the original
    # character offsets so citations quote the extracted page verbatim.
    for sentence in re.finditer(r"[^.!?]+(?:[.!?]|$)", text):
        quote = sentence.group().strip()
        if len(quote) > 2500:
            continue
        if UNSAFE.search(quote):
            continue
        values = {PERIODS[" ".join(m.group().lower().split())] for m in CADENCE.finditer(quote)}
        if ACCESS.search(quote) and REVIEW.search(quote) and values:
            for value in sorted(values):
                results.append(make({"kind": "schedule", "cadence": value}, case, version, locator,
                                    quote, sentence.start()+len(sentence.group())-len(sentence.group().lstrip()), "schedule wording"))
        for match in LICENCE.finditer(quote):
            # Avoid reading a partner's licence as the assessed entity's licence.
            if " ".join(case["entity"].casefold().split()) in " ".join(quote.casefold().split()) and not re.search(r"\b(partner|affiliate|parent)\b", quote, re.I):
                results.append(make({"kind": "licence", "class": match[1].lower()},
                                    case, version, locator, quote,
                                    sentence.start()+len(sentence.group())-len(sentence.group().lstrip()), "licence wording"))
    def emit(fields, start, end, supporting):
        quote = text[start:end]
        if access_records.BLOCKED.search(quote) or any(access_records.BLOCKED.search(text[a:b]) for a,b in supporting):
            return
        proposal = make(fields, case, version, locator, quote, start, "access-review record")
        proposal["fact"].update(fields)
        proposal["uncertainty"][1] = "Event time is read from the cited text and interpreted as Africa/Lagos UTC+01:00. Verify the document time zone."
        proposal["supporting_citations"] = [
            {"version":version,"locator":locator,"excerpt":text[a:b],"character_offset":a}
            for a,b in supporting]
        results.append(proposal)
    access_records.extract(text, emit)
    return results


def make(fields, case, version, locator, quote, offset, method):
    fact = {**fields, "version": version, "locator": locator, "at": case["end"]+"T00:00:00+01:00"}
    return {"fact": fact, "status": "needs_review", "extractor_version": VERSION, "method": method,
            "citation": {"version": version, "locator": locator, "excerpt": quote, "character_offset": offset},
            "uncertainty": ["Confirm the passage applies to this legal entity, application and environment.",
                            "The proposed timestamp uses the assessment end date. Confirm applicability at that date or correct it.",
                            "Confirm the text is an operative statement and check surrounding pages for qualifications."]}
