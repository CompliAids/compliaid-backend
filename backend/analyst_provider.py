"""Loopback-only Ollama transport; no cloud fallback, tools or invented model results."""
import ipaddress
import json
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import URLError, HTTPError
from django.conf import settings


class Unavailable(Exception): pass
class InvalidOutput(Exception): pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None


def configuration():
    base=settings.ANALYST_OLLAMA_URL.rstrip("/"); parts=urlsplit(base)
    try: local=ipaddress.ip_address(parts.hostname or "").is_loopback
    except ValueError: local=False
    if not local or parts.scheme!="http" or parts.username or parts.password or parts.path or parts.query or parts.fragment:
        raise Unavailable("Configure a literal loopback Ollama HTTP URL")
    if not settings.ANALYST_ENABLED: raise Unavailable("AI analyst generation is disabled; configure the local model first")
    return dict(base=base,model=settings.ANALYST_MODEL,timeout=settings.ANALYST_TIMEOUT_SECONDS,
        context=settings.ANALYST_CONTEXT_TOKENS,predict=settings.ANALYST_OUTPUT_TOKENS)


def request(path,payload=None):
    config=configuration()
    data=None if payload is None else json.dumps(payload).encode()
    req=Request(config["base"]+path,data=data,headers={"Content-Type":"application/json"})
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=config["timeout"] if data else 3) as response:
            raw=response.read(262145)
            if len(raw)>262144: raise InvalidOutput("Model response exceeds the bounded response size")
            return json.loads(raw)
    except (URLError,HTTPError,TimeoutError,OSError) as exc: raise Unavailable("Local model service unavailable") from exc
    except (ValueError,UnicodeError) as exc: raise InvalidOutput("Local model returned invalid JSON") from exc


def identity():
    config=configuration(); result=request("/api/tags")
    models=result.get("models",[]) if isinstance(result,dict) else []
    row=next((r for r in models if isinstance(r,dict) and r.get("name")==config["model"]),None)
    if not row or not isinstance(row.get("digest"),str) or not 8<=len(row["digest"])<=80:
        raise Unavailable("Configured model is not installed in the local Ollama service")
    return dict(model=config["model"],digest=row["digest"],provider="ollama/chat/1",parameters=dict(num_ctx=config["context"],num_predict=config["predict"],temperature=0,seed=0,think=False,keep_alive=0))


def generate(messages,schema,expected):
    if identity()!=expected: raise Unavailable("Configured local model changed; create a fresh analyst request")
    p=expected["parameters"]
    result=request("/api/chat",dict(model=expected["model"],messages=messages,format=schema,stream=False,think=False,keep_alive=0,
        options={k:p[k] for k in ("num_ctx","num_predict","temperature","seed")}))
    if (not isinstance(result,dict) or result.get("done") is not True or result.get("done_reason")=="length"
            or not isinstance(result.get("message"),dict) or result["message"].get("tool_calls") or result.get("model")!=expected["model"]):
        raise InvalidOutput("Model response was incomplete or used an unsupported response shape")
    content=result["message"].get("content")
    if not isinstance(content,str) or len(content)>32000: raise InvalidOutput("Missing or oversized model output")
    try: value=json.loads(content)
    except ValueError as exc: raise InvalidOutput("Model output must be a JSON object") from exc
    if identity()!=expected: raise Unavailable("Configured local model changed during generation")
    return value,{k:result[k] for k in ("eval_count","prompt_eval_count","total_duration") if type(result.get(k)) is int}
