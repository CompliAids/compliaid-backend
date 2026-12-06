"""Request correlation and deliberately allowlisted structured operational logs."""
import json
import logging
import time
from uuid import UUID, uuid4
from django.utils import timezone

from . import models

logger = logging.getLogger("compliance.operations")


class RequestLogMiddleware:
    def __init__(self,get_response): self.get_response = get_response

    def __call__(self,request):
        try: identity = UUID(request.headers.get("X-Request-ID",""))
        except (ValueError,TypeError,AttributeError): identity = uuid4()
        request.request_id = identity
        started = time.monotonic()
        response = self.get_response(request)
        match = getattr(request,"resolver_match",None)
        route = (match.route if match else "unmatched")[:240]
        values = dict(event="http_request",at=timezone.now().isoformat(),request_id=str(identity),method=request.method[:12],route=route,
            status=response.status_code,duration_ms=round((time.monotonic()-started)*1000,2))
        # No URL/query/body/header/cookie, exception text, document text or contact data.
        logger.log(logging.ERROR if response.status_code>=500 else logging.INFO,json.dumps(values))
        response["X-Request-ID"] = str(identity)
        if response.status_code>=500 and request.path_info not in ("/health/ready","/health/live"):
            try:
                models.RequestFailure.objects.create(request_id=identity,method=request.method[:12],route=route,status_code=response.status_code)
            except Exception:
                pass  # A database outage must not replace the original response or hide its log.
        return response
