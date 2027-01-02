"""Loopback-only Ollama transport; no cloud fallback, tools or invented model results."""
import ipaddress
import json
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import URLError, HTTPError
from django.conf import settings


class Unavailable(Exception): pass
class InvalidOutput(Exception): pass
class GenerationTimeout(Unavailable): pass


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


def ollama_identity():
    config=configuration(); result=request("/api/tags")
    models=result.get("models",[]) if isinstance(result,dict) else []
    row=next((r for r in models if isinstance(r,dict) and r.get("name")==config["model"]),None)
    if not row or not isinstance(row.get("digest"),str) or not 8<=len(row["digest"])<=80:
        raise Unavailable("Configured model is not installed in the local Ollama service")
    return dict(model=config["model"],digest=row["digest"],provider="ollama/chat/1",parameters=dict(num_ctx=config["context"],num_predict=config["predict"],temperature=0,seed=0,think=False,keep_alive=0))


def ollama_generate(messages,schema,expected):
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


def lfm3_request(path, payload=None, timeout=None):
    if not settings.ANALYST_ENABLED or len(settings.LFM3_SECRET) < 32:
        raise Unavailable("Local inference is disabled or missing its service credential")
    try:
        port = int(settings.LFM3_PORT)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError as exc:
        raise Unavailable("Invalid local inference port") from exc
    req = Request(f"http://127.0.0.1:{port}/{path}",
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={"Authorization": "Bearer " + settings.LFM3_SECRET, "Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=timeout or settings.ANALYST_TIMEOUT_SECONDS) as response:
            raw = response.read(262145)
        if len(raw) > 262144:
            raise InvalidOutput("Oversized local response")
        return json.loads(raw)
    except HTTPError as exc:
        if exc.code == 504:
            raise GenerationTimeout("Local inference exceeded its generation deadline") from exc
        if exc.code == 422:
            raise InvalidOutput("Invalid or incomplete model output") from exc
        raise Unavailable("Local inference service unavailable") from exc
    except TimeoutError as exc:
        if payload is not None:
            raise GenerationTimeout("Local inference exceeded its request deadline") from exc
        raise Unavailable("Local inference service unavailable") from exc
    except (OSError, URLError) as exc:
        if payload is not None and isinstance(getattr(exc, "reason", None), TimeoutError):
            raise GenerationTimeout("Local inference exceeded its request deadline") from exc
        raise Unavailable("Local inference service unavailable") from exc
    except ValueError as exc:
        raise InvalidOutput("Invalid local response") from exc


def identity():
    if settings.ANALYST_PROVIDER == "ollama":
        return ollama_identity()
    if settings.ANALYST_PROVIDER != "lfm3":
        raise Unavailable("Analyst provider disabled or unknown")
    result = lfm3_request("ready", timeout=3)
    if not isinstance(result, dict) or any(result.get(k) != v for k, v in LFM3_PIN.items()):
        raise Unavailable("Unexpected local model identity")
    return result


def generate(messages, schema, expected):
    if settings.ANALYST_PROVIDER == "ollama":
        return ollama_generate(messages, schema, expected)
    if identity() != expected:
        raise Unavailable("Local model identity changed")
    result = lfm3_request("generate", dict(messages=messages, schema=schema, expected=expected))
    if not isinstance(result, dict) or result.get("identity") != expected:
        raise Unavailable("Local model identity changed")
    if not isinstance(result.get("output"), dict) or not isinstance(result.get("metrics"), dict):
        raise InvalidOutput("Invalid local model result")
    return result["output"], {k: v for k, v in result["metrics"].items()
                              if k in ("eval_count", "prompt_eval_count") and type(v) is int}


LFM3_PIN = {'model': 'LFM3-1.7B-FIRST_STAGE', 'revision': 'f72dfe953f534820b0cbbbff63b003fd2d43ced5', 'digest': 'fa92e917f86411a4b93b747b6e6534722f3f5976aa8ea60bb151ab3209bea5de', 'provider': 'local-transformers/cpu-memory-efficient-experimental/2', 'mode': 'FP16_UNMERGED', 'reference_dtype': 'FP16', 'quant_engine': None, 'quantized_modules': [], 'parameters': {'num_ctx': 1024, 'num_predict': 320, 'temperature': 0, 'think': False}}
