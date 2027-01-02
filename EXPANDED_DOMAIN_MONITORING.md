# Expanded verified-domain monitoring

The domain collector now supports broader DNS/email/web observations and optional
TCP reachability checks for every verified native-workspace domain. AI and AWS
collector behaviour are unchanged.

## Included observations

- A/AAAA, MX, TXT, CAA, DMARC, NS and SOA lookups, with empty answers distinguished
  from failed queries. The resolver AD signal is preserved without declaring a
  false AD flag to be a DNSSEC failure.
- SPF record presence and basic unrestricted/multiple-record review; DMARC basic
  policy/monitoring mode; up to three customer-provided DKIM selectors. No selector
  guessing, mail delivery, signature verification or full SPF include evaluation.
- Verified TLS/certificate expiry and negotiated protocol (not enumeration of all
  supported TLS versions/ciphers).
- HSTS, CSP, content-type sniffing protection, framing headers/directives,
  Referrer-Policy, Permissions-Policy and cross-origin isolation header presence.
  Optional policies remain contextual; presence is not a complete policy audit.
- Cookie Secure/HttpOnly/SameSite attribute observations, with no cookie names or
  values retained. No cookies on this response means Not assessed, not Missing.
- Optional bounded GET comparison after HTTPS HEAD 404/405, with the HEAD status
  preserved. No response body is retained and redirects are never followed.
- HTTP 80 redirect observations when that port is explicitly included in scope.
- Optional TCP connect-and-close observations on 29 common ports: 21, 22, 25, 53,
  80, 110, 143, 389, 443, 445, 465, 587, 636, 993, 995, 1433, 1521, 2375, 3306,
  3389, 5432, 5672, 5900, 6379, 8080, 8443, 9200, 11211 and 27017.

## Authority and bounds

Existing domains retain an empty optional scope: no TCP sweep, HTTP-80 observation
or GET fallback starts automatically. Native owners/admins must save a verified
domain's scope, with explicit network authorisation for the selected ports.
A domain TXT proof is not represented as independent proof of network ownership.
The UI calls out CDN/shared-host edges versus origins and the need for appropriate
network permission.

`GET /v1/posture/schema` exposes the supported bounded choices.
`PATCH /v1/posture/assets/{id}/scope` requires current `base_revision` and exactly
an `options` object containing supported `tcp_ports`, `ports_authorized`,
`dkim_selectors` and `allow_get_fallback` fields. Invalid/duplicate ports, booleans
masquerading as port numbers, unknown fields and selector hostnames are rejected.

Each run snapshots its validated scope. Changing scope cancels active old-scope
jobs; worker publication also checks scope equality. Revocation clears optional
scope/port authorisation as well as rotating the DNS proof. Historical evidence
is retained. An unchanged scope save does not cancel a running observation.

The exact hostname's addresses are resolved once and all must be public. HTTP,
TLS and TCP connections use pinned addresses; neither redirects nor linked hosts
are followed. At most two addresses and six concurrent TCP connects are used,
with sub-second per-connect timeouts and a bounded collector/subprocess deadline.
No login, service commands, banner reads, credential checks or exploitation is
performed. Accepted, refused and unconfirmed connections are distinguished;
refusal is not labelled as a discovered service, and timeout is not called closed.
Only common service labels are shown, not claimed protocol identification.

Public CDN/shared-host results describe that edge, not an origin server. Other
addresses and timed-out checks remain explicit coverage limitations. Readability
cards can filter by Passed, Needs attention, Missing and Not assessed; TCP
observations are shown separately without turning open ports into automatic
vulnerabilities or compliance failures.

## Local validation

- `var/expanded-domain-backend-final.log`: 85 passed across posture, snapshots,
  AWS boundaries, readable summaries and new scope/port/cookie tests.
- `var/expanded-domain-browser-tests.log`: 5 passed, including explicit port
  approval, exact saved payload, reachability labels, status filtering, existing
  DNS copying and domain history/revocation behaviour. Network data is mocked.
- Typecheck and production build passed (`var/expanded-domain-build.log`).
- Django migration drift check: no changes detected.
- Additive migration 0046 was applied after creating local SQLite backup
  `var/posture-before-0046.sqlite3`. No customer record was deleted.
- No live TCP port sweep was performed during implementation; tests use mocked
  sockets/provider responses. Enabling a scope does not itself run a manual check,
  but it applies to future authorised scheduled/manual collections.

No commit, push or production/cloud configuration change was performed. Normal
local API, worker and frontend were restarted with inference disabled.
