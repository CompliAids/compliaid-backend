"""Plain-language interpretation of bounded domain observations, including old runs."""
from collections import Counter
import re
from urllib.parse import urlsplit

LABELS={"passed":"Passed","missing":"Missing record","needs_attention":"Needs attention","not_assessed":"Not assessed"}

def describe(value):
    checks=[];dns=value.get("dns",{});tls=value.get("tls",{});http=value.get("http",{})
    coverage={row.get("check"):row for row in value.get("coverage",[])}
    rules={row.get("check_id"):row for row in value.get("posture_evaluation",{}).get("checks",[])}
    findings=value.get("findings",[])
    def add(key,title,status,detail,next_step=""):
        checks.append(dict(id=key,title=title,status=status,label=LABELS[status],detail=detail,next_step=next_step))
    addresses=value.get("addresses",[])
    add("dns","Public DNS resolution","passed" if addresses else "not_assessed",
        "The hostname resolves to public addresses." if addresses else "No confirmed public address observation is available.",
        "" if addresses else "Check DNS configuration or rerun the check.")
    tls_rule=rules.get("EXT-02",{})
    if any(row.get("id")=="tls_certificate" for row in findings):
        add("tls","HTTPS certificate","needs_attention","Certificate validation failed.","Check the hostname, certificate trust chain and expiry with your hosting provider.")
    elif tls.get("certificate_verified"):
        soon=tls_rule.get("outcome")=="Failed" or (tls.get("days_until_expiry") is not None and tls["days_until_expiry"]<30)
        expiry=tls.get("certificate_expires_at")
        add("tls","HTTPS certificate","needs_attention" if soon else "passed" if expiry else "not_assessed",f"Certificate validated. Expiry: {expiry}." if expiry else "Certificate validation succeeded; expiry details were not recorded.","Check certificate renewal." if soon else "")
    else:add("tls","HTTPS certificate","not_assessed","A validated HTTPS certificate was not recorded.","Review collection coverage and retry.")
    code=http.get("status_code")
    success=isinstance(code,int) and 200<=code<300
    if success:add("http","Homepage response","passed",f"{http.get('method','HEAD')} / returned HTTP {code}.")
    elif isinstance(code,int):
        if code==404:detail="The homepage path / returned HTTP 404 (not found).";action="Check that this hostname is attached to the correct hosting deployment and that / is served. Review Cloudflare routing if used."
        elif 300<=code<400:detail=f"The homepage returned HTTP {code}, a redirect. The destination was not followed.";action="Confirm that the redirect destination is expected and verify that hostname separately."
        elif code==405:detail="The server does not support the HEAD request used by this check.";action="Check the site's HEAD handling; this result does not establish whether a browser GET works."
        else:detail=f"The homepage returned HTTP {code}.";action="Review website availability, access rules and hosting configuration."
        add("http","Homepage response","needs_attention",detail,action)
    else:add("http","Homepage response","not_assessed","No HTTP response was recorded.","Review DNS/TLS and collection coverage before retrying.")
    for key,title,header in [("hsts","HSTS browser protection","hsts"),("csp","Content Security Policy","csp")]:
        if not success:
            add(key,title,"not_assessed",f"Not assessed because the homepage did not return a successful response{f' (HTTP {code})' if code else ''}.","Resolve or explain the website response, then rerun. This is not a confirmed missing-header finding.")
        elif not http.get(header):add(key,title,"needs_attention",f"No {title} header was recorded on the successful response.","Review and configure the header for this application where appropriate.")
        elif key=="hsts" and rules.get("EXT-03",{}).get("outcome")=="Failed":add(key,title,"needs_attention","HSTS is disabled or does not meet the selected check.","Review the Strict-Transport-Security header.")
        elif key=="hsts" and rules.get("EXT-03",{}).get("outcome")!="Passed":add(key,title,"not_assessed","An HSTS header was recorded, but a valid max-age and TLS condition were not established.","Review the header value and TLS result.")
        else:add(key,title,"passed",f"{title} header was present on the observed response. Header presence alone is not a policy-quality audit.")
    for key,title,action in [("DMARC","DMARC email policy","If this domain sends mail, review DMARC with your email provider. Absence alone does not prove a vulnerability."),("CAA","CAA certificate policy","CAA is optional. Consider defining which certificate authorities may issue certificates for your domain.")]:
        status=coverage.get(key,{})
        known_absent=not dns.get(key) and (key in dns and status.get("status") in ("collected","no_record"))
        if dns.get(key):add(key.lower(),title,"passed",f"{key} records were returned. Their policy contents have not been audited.")
        elif known_absent:add(key.lower(),title,"missing",f"No {key} record was returned for the exact queried hostname.",action)
        else:add(key.lower(),title,"not_assessed",f"The {key} lookup did not complete or is not present in this older observation.","Retry the lookup; do not treat unavailable data as a missing record.")
    # Expanded checks appear only when this observation actually collected their inputs.
    for record,title in (("NS","Name-server records"),("SOA","DNS zone metadata")):
        if record in dns:
            present=bool(dns[record])
            add(record.lower(),title,"passed" if present else "not_assessed",f"{len(dns[record])} {record} record(s) returned." if present else f"No {record} record was returned at this exact hostname; a subdomain may use its parent zone.","" if present else "Review the actual DNS zone before treating this as a configuration issue.")
    if "TXT" in dns:
        spf=[record for record in dns["TXT"] if re.match(r"^v=spf1(?:\s|$)",record,re.I)]
        if not spf:add("spf","SPF email sender policy","missing","No SPF record was returned at this hostname.","If this domain sends mail, configure SPF with your email provider; application subdomains may not send mail.")
        elif len(spf)>1 or re.search(r"(?:^|\s)\+?all(?:\s|$)",spf[0],re.I):add("spf","SPF email sender policy","needs_attention","Multiple SPF records or an unrestricted all mechanism were observed.","Review the sender policy with your email provider. This is not a complete SPF evaluation.")
        else:add("spf","SPF email sender policy","passed","One SPF record was returned. Include chains, DNS-lookup limits and sender alignment were not tested.")
    if dns.get("DMARC"):
        records=[record for record in dns["DMARC"] if record.lower().startswith("v=dmarc1")]
        policy=re.search(r"(?:^|;)\s*p\s*=\s*(none|quarantine|reject)\s*(?:;|$)",records[0],re.I) if len(records)==1 else None
        row=next(item for item in checks if item["id"]=="dmarc")
        if not policy:row.update(status="needs_attention",label=LABELS["needs_attention"],detail="A single DMARC record with a recognised policy was not established.",next_step="Review the record with your email provider before changing enforcement.")
        elif policy[1].lower()=="none":row.update(status="needs_attention",label=LABELS["needs_attention"],detail="DMARC is in monitoring-only mode (p=none).",next_step="Confirm whether monitoring-only mode is intentional. Validate SPF/DKIM alignment before enforcing a stronger policy.")
    for key,records in dns.items():
        if key.startswith("DKIM:"):
            selector=key.split(":",1)[1]
            valid=any("p=" in record and bool(re.search(r"(?:^|;)\s*p\s*=\s*[^;\s]+",record)) for record in records)
            if records:add("dkim_"+selector,"DKIM selector "+selector,"passed" if valid else "needs_attention","A public key was returned; signatures and alignment were not tested." if valid else "A usable DKIM public-key declaration was not established.","" if valid else "Check this exact selector with your email provider.")
            elif coverage.get(key,{}).get("status")=="no_record":add("dkim_"+selector,"DKIM selector "+selector,"missing","No record was returned for this supplied selector.","Confirm the selector and DNS zone with your email provider. Selectors are not guessed.")
            else:add("dkim_"+selector,"DKIM selector "+selector,"not_assessed","The selector lookup did not complete.","Retry the lookup; unavailable data is not a missing key.")
    if "dnssec" in value:
        confirmed=value["dnssec"].get("resolver_authenticated") is True
        add("dnssec","DNSSEC resolver validation","passed" if confirmed else "not_assessed","The resolver reported an authenticated DNS response." if confirmed else "DNSSEC validation was not confirmed by this resolver response.","" if confirmed else "A false AD flag alone does not establish a broken or unsigned zone.")
    if tls.get("negotiated_version"):
        version=tls["negotiated_version"]
        add("tls_protocol","Negotiated TLS protocol","passed" if version in ("TLSv1.2","TLSv1.3") else "needs_attention",f"This connection negotiated {version}. Other supported versions and ciphers were not enumerated.")
    headers=http.get("headers")
    if isinstance(headers,dict):
        for key,title in [("x-content-type-options","Content-type sniffing protection"),("referrer-policy","Referrer policy"),("permissions-policy","Browser permissions policy"),("cross-origin-opener-policy","Cross-origin opener policy"),("cross-origin-resource-policy","Cross-origin resource policy"),("cross-origin-embedder-policy","Cross-origin embedder policy")]:
            if not success:add(key,title,"not_assessed","Security headers were not assessed on an unsuccessful response.","Resolve or explain the homepage response, then rerun.")
            elif not headers.get(key):add(key,title,"missing","The header was not present on this successful response.","Review whether this policy fits the application; missing optional isolation policies are not automatic vulnerabilities.")
            elif key=="x-content-type-options" and headers[key].lower().strip()!="nosniff":add(key,title,"needs_attention","The header did not specify nosniff.","Review the header value with the website operator.")
            else:add(key,title,"passed","The header was present; its complete application-specific policy was not audited.")
        protected=bool(headers.get("x-frame-options") or re.search(r"(?:^|;)\s*frame-ancestors\s",http.get("csp") or "",re.I))
        add("frame_protection","Page framing protection","not_assessed" if not success else "passed" if protected else "missing","Not assessed because the response was not successful." if not success else "A framing header or CSP directive was returned; its full policy was not audited." if protected else "No X-Frame-Options or CSP frame-ancestors directive was recorded.","" if protected else "Check whether this page should be embeddable before changing its framing policy.")
    if success and "cookie_flags" in http:
        cookies=http["cookie_flags"]
        flagged=any(not row.get("secure") or not row.get("http_only") or not row.get("same_site") for row in cookies)
        add("cookie_flags","Observed cookie security attributes","not_assessed" if not cookies else "needs_attention" if flagged else "passed","No cookies were set on this response; session cookies were not assessed." if not cookies else "One or more observed cookies lack Secure, HttpOnly or SameSite." if flagged else "Observed cookies set Secure, HttpOnly and SameSite. Cookie values were not retained.","Some client-readable preference cookies are intentional. Review session cookies in their application context." if flagged else "")
    if 80 in value.get("scope",{}).get("tcp_ports",[]):
        plain=value.get("http80",{});target=urlsplit(plain.get("location") or "")
        redirect=plain.get("status_code") in (301,302,303,307,308) and target.scheme=="https" and target.hostname==value.get("host")
        add("http80","HTTP-to-HTTPS redirect","not_assessed" if not plain else "passed" if redirect else "needs_attention","No HTTP-port response was collected." if not plain else "HTTP redirects to HTTPS on the same hostname; the destination was not followed." if redirect else f"HTTP returned {plain.get('status_code')} without a confirmed same-host HTTPS redirect.","Review website routing; another-host redirects are not followed or automatically approved." if not redirect else "")
    counts=Counter(row["status"] for row in checks)
    attention=counts["needs_attention"]>0
    return dict(status="needs_attention" if attention else "partial" if counts["not_assessed"] else "selected_checks_complete",
        headline="Website or configuration needs attention" if attention else "Some checks could not be assessed" if counts["not_assessed"] else "Selected checks completed",
        counts={key:counts[key] for key in LABELS},checks=checks,
        note="These are bounded observations, not an overall security score or compliance approval. Missing optional records are not automatic failures.",
        automatic_findings_count=len(findings),captured_at=value.get("captured_at"))
