"""One opt-in direct-model diagnostic after the end-to-end benchmark.

Reuses two real retrieved fictional PDF chunks; narrower task/context/schema.
This does not publish output, change the backend prompt or approve any fact.
"""
import copy
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
import django
django.setup()
from backend import analyst, analyst_provider as provider
from tests.test_live_analyst import MemorySampler

if __name__=="__main__":
    report=json.loads((ROOT/"var/analyst-live-benchmark.json").read_text(encoding="utf-8"))
    case=next(c for c in report["cases"] if c["id"]=="complete_pdf_facts")
    bundle=copy.deepcopy(case["retrieval"])
    evidence=[s for s in bundle["sources"] if s["kind"]=="evidence"]
    evidence.sort(key=lambda s:-(sum(term in s["text"] for term in ("absent for U202","approve_refund","Remove","R01 completed"))))
    bundle["sources"]=[dict(s,citation_id="E"+str(i+1)) for i,s in enumerate(evidence[:2])]
    bundle["question"]="For this fictional exercise, state one short documentary fact: was approve_refund absent for U202 after CH-71? Return exactly one fact_suggestion with one short exact quote, not a general compliance conclusion."
    schema=analyst.generation_schema(bundle)
    claims=schema["properties"]["claims"]; claims["maxItems"]=1
    claims["items"]["properties"]["citation_ids"]["maxItems"]=1
    identity=provider.identity()
    result=dict(real_inference=True,diagnostic_only=True,model=identity,sources=bundle["sources"],question=bundle["question"],
        differences="Two evidence chunks, one targeted claim, mode-specific kind and enumerated citation IDs. No backend output published or human approval granted.")
    monitor=MemorySampler(); monitor.start(); start=time.perf_counter()
    captured=[]; request=provider.request
    def record(path,payload=None):
        response=request(path,payload)
        if path=="/api/chat": captured.append(response)
        return response
    provider.request=record
    try:
        value,metrics=provider.generate(analyst.messages(bundle),schema,identity)
        result.update(wire_output=value,metrics=metrics,prompt_version=analyst.PROMPT_VERSION)
        try:
            result["output"]=analyst.resolve_output(value,bundle)
            result["citation_and_shape_validation"]="passed"
        except provider.InvalidOutput: result["citation_and_shape_validation"]="failed"
    except (provider.Unavailable,provider.InvalidOutput) as exc: result["error"]=type(exc).__name__
    finally:
        provider.request=request
        result.update(wall_seconds=round(time.perf_counter()-start,3),memory=monitor.finish(),raw_chat_responses=captured)
        (ROOT/"var/analyst-compact-probe.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k not in ("sources","raw_chat_responses","memory")},indent=2))
