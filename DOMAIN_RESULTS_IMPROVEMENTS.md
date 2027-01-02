# Readable domain monitoring results

The Security & posture domain view now explains Passed, Needs attention, Missing
records and Not assessed separately, with counts, evidence and next steps. It is
general functionality for every claimed domain, not a domain-specific exception.

- The backend derives `review_summary` from stored observations when returning
  history and latest-run summaries. Existing raw observations are not rewritten;
  existing records benefit on refresh without a new collection.
- A homepage 404, redirect, access error or unsupported HEAD method has an explicit
  explanation. An unsuccessful response leaves HSTS/CSP Not assessed rather than
  asserting that a successful page is missing those headers.
- DNS NOERROR with an empty answer is No record; NXDOMAIN is No record; other DNS
  errors are Not collected. Unavailable or absent historical data is not labelled
  as a confirmed missing record.
- Missing DMARC is contextual to mail use; CAA is explicitly optional. Neither
  turns into an unsupported whole-domain vulnerability/compliance claim.
- A successful collection can still need attention. The inventory no longer
  labels a TLS-valid but HTTP-404/incomplete observation as low exposure.
- Results precede scheduling controls. Raw observations/coverage remain under
  Details; assignable findings appear only when present. New 4xx/5xx observations
  produce an explicit low-severity website-response review finding.
- Failed/pending runs explain that no completed security observation exists.

No DNS, hosting routes or cloud configuration was changed. A site-specific
investigation was stopped when the user requested a general product improvement.
The bounded collector still checks the authorised hostname, TCP 443 and HEAD /,
without redirects, alternate-host crawling, a port scan or penetration testing.

Validation:

- `var/domain-results-backend-tests.log`: 34 passed, covering readable summaries,
  lookup failures/empty DNS, redirects/405/404, posture authority, AWS linkage and
  existing evidence processing.
- `var/domain-results-browser-final.log`: 5 passed, covering the summary display,
  historical/revoked observations, AWS declaration UI and exact-copy DNS controls.
- `var/domain-results-build.log`: production build passed; typecheck also passed.
- Browser screenshot inspected: `var/domain-results-readable.png` (synthetic data).

Normal frontend, API and worker were started with AI disabled. Local entry point:
http://127.0.0.1:3000/security
