"""Isolated, bounded public-domain observations. Never logs in or follows redirects."""
import ipaddress
import json
import socket
import ssl
import sys
import time
import shlex
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from http.cookies import SimpleCookie
from urllib.parse import urlencode,urlsplit,urlunsplit
from urllib.request import urlopen
if __package__:
    from .posture_scope import PORTS,MAX_ADDRESSES,options
else:
    from posture_scope import PORTS,MAX_ADDRESSES,options

HEADERS=("strict-transport-security","content-security-policy","x-content-type-options","x-frame-options","referrer-policy","permissions-policy","cross-origin-opener-policy","cross-origin-resource-policy","cross-origin-embedder-policy")

def public(value):
    ip=ipaddress.ip_address(value)
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and not (getattr(ip,"ipv4_mapped",None) and not ip.ipv4_mapped.is_global)

def txt(value):
    try:return "".join(shlex.split(value))
    except ValueError:return value.strip('"')

def http_observation(host,address,port=443,method="HEAD",timeout=3):
    tls={};expires=time.monotonic()+6
    with socket.create_connection((address,port),timeout=timeout) as tcp:
        stream=ssl.create_default_context().wrap_socket(tcp,server_hostname=host) if port==443 else tcp
        try:
            if port==443:
                cert=stream.getpeercert();expiry=ssl.cert_time_to_seconds(cert["notAfter"])
                tls=dict(negotiated_version=stream.version(),cipher=stream.cipher()[0],certificate_expires_at=datetime.fromtimestamp(expiry,timezone.utc).isoformat(),days_until_expiry=int((expiry-time.time())//86400),certificate_verified=True)
            stream.settimeout(timeout)
            stream.sendall((method+" / HTTP/1.1\r\nHost: "+host+"\r\nUser-Agent: CompliAid-posture/1\r\nConnection: close\r\n\r\n").encode("ascii"))
            raw=b""
            while b"\r\n\r\n" not in raw and len(raw)<32768:
                remaining=expires-time.monotonic()
                if remaining<=0:raise TimeoutError("http_observation_deadline")
                stream.settimeout(min(timeout,remaining))
                block=stream.recv(min(4096,32768-len(raw)))
                if not block:break
                raw+=block
            if b"\r\n\r\n" not in raw:raise ValueError("headers_incomplete")
            lines=raw.split(b"\r\n\r\n",1)[0].decode("iso-8859-1").split("\r\n")
            code=int(lines[0].split()[1]);headers={};cookie_flags=[];location=None
            for line in lines[1:101]:
                if ":" not in line:continue
                key,value=line.split(":",1);key=key.lower().strip();value=value.strip()[:2000]
                if key in HEADERS:headers[key]=value
                elif key=="location":
                    target=urlsplit(value)
                    location=urlunsplit((target.scheme,target.hostname or "",target.path,"",""))[:1000]
                elif key=="set-cookie" and len(cookie_flags)<20:
                    jar=SimpleCookie()
                    try:jar.load(value)
                    except Exception:continue
                    for cookie in jar.values():
                        if len(cookie_flags)>=20:break
                        cookie_flags.append(dict(secure=bool(cookie["secure"]),http_only=bool(cookie["httponly"]),same_site=cookie["samesite"].lower() or None))
            # Cookies and response bodies are never preserved, only bounded security attributes.
            return dict(status_code=code,hsts=headers.get("strict-transport-security"),csp=headers.get("content-security-policy"),headers=headers,cookie_flags=cookie_flags,location=location,redirect_followed=False,path="/",method=method),tls
        finally:
            if stream is not tcp:stream.close()

def port_observations(addresses,ports,deadline):
    if not addresses or any(not public(address) for address in addresses) or any(type(port) is not int or port not in PORTS for port in ports):raise ValueError("public_scope_required")
    selected=sorted(addresses,key=lambda value:(ipaddress.ip_address(value).version,value))[:MAX_ADDRESSES]
    def check(item):
        address,port=item
        remaining=deadline-time.monotonic()
        row=dict(address=address,port=port,common_use=PORTS[port])
        if remaining<=0:return dict(**row,state="not_confirmed",reason="collection_deadline")
        try:
            with socket.create_connection((address,port),timeout=min(.65,remaining)):pass
            return dict(**row,state="reachable",reason="tcp_connection_accepted")
        except ConnectionRefusedError:return dict(**row,state="refused",reason="tcp_connection_refused")
        except (OSError,TimeoutError):return dict(**row,state="not_confirmed",reason="timeout_or_network_filtering")
    with ThreadPoolExecutor(max_workers=6) as pool:rows=list(pool.map(check,[(address,port) for address in selected for port in ports]))
    return dict(requested_ports=ports,addresses_checked=selected,unassessed_addresses=len(addresses)-len(selected),observations=rows,limitation="A TCP connection does not identify the service or prove a vulnerability. CDN/shared-host results describe its public edge, not an origin server. No banners, commands or login attempts were sent.")

def probe(host,scope=None):
    if not isinstance(host,str) or len(host)>253 or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*",host):raise ValueError("exact_hostname_required")
    scope=options(scope or {});started=time.monotonic();deadline=started+26
    result=dict(host=host,captured_at=datetime.now(timezone.utc).isoformat(),scope=scope,dns={},tls={},http={},findings=[],coverage=[])
    addresses=sorted({row[4][0] for row in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)})
    if not addresses or any(not public(a) for a in addresses):raise ValueError("public_scope_required")
    result["addresses"]=addresses
    queries=[(1,"A",host),(28,"AAAA",host),(15,"MX",host),(16,"TXT",host),(257,"CAA",host),(16,"DMARC","_dmarc."+host),(2,"NS",host),(6,"SOA",host)]
    queries.extend((16,"DKIM:"+selector,selector+"._domainkey."+host) for selector in scope["dkim_selectors"])
    for qtype,label,name in queries:
        remaining=started+8-time.monotonic()
        if remaining<=0:result["coverage"].append(dict(check=label,status="not_collected",reason="dns_deadline"));continue
        try:
            with urlopen("https://dns.google/resolve?"+urlencode({"name":name,"type":qtype,"do":"1"}),timeout=min(2,remaining)) as response:raw=response.read(32769)
            if len(raw)>32768:raise ValueError()
            data=json.loads(raw);values=[a.get("data","") for a in data.get("Answer",[]) if a.get("type")==qtype]
            result["dns"][label]=[txt(value) for value in values] if qtype==16 else values
            rcode=data.get("Status");status="collected" if rcode==0 and values else "no_record" if rcode in (0,3) else "not_collected"
            result["coverage"].append(dict(check=label,status=status,rcode=rcode,**({"reason":"dns_lookup_failed"} if status=="not_collected" else {})))
            if label=="A":result["dnssec"]=dict(resolver_authenticated=data.get("AD") is True,limitation="A false AD flag does not by itself prove DNSSEC is absent or broken.")
        except Exception:result["coverage"].append(dict(check=label,status="not_collected",reason="dns_query_unavailable"))
    try:
        http,tls=http_observation(host,addresses[0]);result["http"]=http;result["tls"]=tls
        if scope["allow_get_fallback"] and http["status_code"] in (404,405) and time.monotonic()<started+17:
            try:
                fallback,_=http_observation(host,addresses[0],method="GET",timeout=2)
                fallback["head_status_code"]=http["status_code"];result["http"]=http=fallback
            except Exception:result["coverage"].append(dict(check="https_get",status="not_collected",reason="fallback_unavailable"))
        if tls.get("days_until_expiry",90)<30:result["findings"].append(dict(id="tls_expiry",title="TLS certificate expires within 30 days",severity="medium",source="TLS certificate",status="needs_review"))
        code=http["status_code"]
        if 200<=code<300:
            for header,title,severity in [("strict-transport-security","HSTS header was not present on the observed response","medium"),("content-security-policy","CSP header was not present on the observed response","low")]:
                if header not in http["headers"]:result["findings"].append(dict(id=header,title=title,severity=severity,source="HTTPS "+http["method"]+" /",status="needs_review"))
        else:
            result["coverage"].append(dict(check="http_headers",status="needs_review",reason="non_success_response_or_redirect"))
            if code>=400:result["findings"].append(dict(id="http_response",title=f"Homepage returned HTTP {code}; review website routing or access",severity="low",source="HTTPS "+http["method"]+" /",status="needs_review"))
        result["coverage"].append(dict(check="https_head",status="collected"))
    except ssl.SSLCertVerificationError:
        result["findings"].append(dict(id="tls_certificate",title="TLS certificate validation failed",severity="high",source="TLS handshake",status="needs_review"));result["coverage"].append(dict(check="https_head",status="not_collected",reason="certificate_validation_failed"))
    except Exception:result["coverage"].append(dict(check="tls_http",status="not_collected",reason="handshake_or_headers_unavailable"))
    if 80 in scope["tcp_ports"] and time.monotonic()<started+20:
        try:result["http80"],_=http_observation(host,addresses[0],port=80,timeout=2)
        except Exception:result["coverage"].append(dict(check="http80",status="not_collected",reason="http_unavailable"))
    if scope["tcp_ports"]:
        result["ports"]=port_observations(addresses,scope["tcp_ports"],deadline)
        partial=result["ports"]["unassessed_addresses"] or any(row["state"]=="not_confirmed" for row in result["ports"]["observations"])
        result["coverage"].append(dict(check="tcp_ports",status="partial" if partial else "collected",reason="bounded_connect_checks"))
    result["limitations"]=["Only the exact verified hostname and public, pinned addresses were contacted; redirects were not followed.","HTTPS HEAD / is collected; GET comparison and HTTP 80 require saved scope. Response bodies and cookie values are not retained.","Optional TCP checks cover only approved common ports on at most two resolved public addresses; they do not identify services or test exploitation.","Public CDN or shared-host observations do not establish origin-server exposure.","Negotiated TLS does not enumerate every supported protocol or cipher. Missing email records on an application hostname do not establish a mail-security failure.","No compliance approval or authenticated application testing was performed."]
    return result

if __name__=="__main__":
    try:print(json.dumps(probe(sys.argv[1],json.loads(sys.argv[2]) if len(sys.argv)>2 else {}),sort_keys=True))
    except Exception:print(json.dumps({"error":"public_scope_or_dns_unavailable"}));sys.exit(2)
