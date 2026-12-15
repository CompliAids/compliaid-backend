# Source integrity, trusted proxies and production MFA keys

Implemented 10 December 2026. API-only changes; no database migration or regulatory
mapping change. Other security-review findings remain outside this correction.

## Byte-preserving regulatory sources

`/.gitattributes` marks `/research/library/** -text`. These files are archived
evidence, not source code to be converted between LF and CRLF. Their recorded
SHA-256 values and original bytes must stay unchanged.

Twelve HTML Git blobs differed from the recorded originals, although the local
files were intact. Only those twelve originals and `.gitattributes` were staged;
Git's cached clean-filter results required an explicit `git add --renormalize` for
those exact paths. All 63 manifest-listed, version-controlled originals were then
checked against the staged bytes. This does not commit, push or rewrite history.

The NIST informative-reference HTML file remains intentionally excluded because
it contains an embedded token. Its local original/provenance are retained; it is
not redacted, rehashed, silently replaced or re-added. A clean checkout has an
explicitly unavailable research source for this file; the importer continues to
record that acquisition/import issue. No checksum check is disabled.

Regression tests verify the manifest-listed originals and stage/export mixed
line-ending evidence in an isolated Git repository under both `core.autocrlf=true`
and `false`. Actual Linux execution remains separate from these checkout tests.

## Trusted proxy settings

Direct connections remain the default. The app ignores forwarding headers unless
proxy mode is explicitly enabled and the immediate `REMOTE_ADDR` belongs to a
configured proxy network. Example values for an operator-selected deployment:

```powershell
$env:COMPLIANCE_PROXY_ENABLED = '1'
$env:COMPLIANCE_TRUSTED_PROXIES = '10.0.0.5/32'
$env:DJANGO_ALLOWED_HOSTS = 'api.example.com'
# Only when this is an intended browser origin distinct from the API origin:
$env:DJANGO_CSRF_TRUSTED_ORIGINS = 'https://app.example.com'
```

Use actual proxy addresses and actual host/origin names. IPs and canonical CIDRs
are accepted; empty enabled configurations, invalid networks and `/0` trust are
rejected at startup. IPv4 and IPv6 are supported. Keep the allowlist narrow and
restrict network access to the service appropriately. These settings do not
provision a proxy, TLS certificates, load balancer or CORS policy.

The selected edge must:

- Replace `X-Forwarded-Proto` with exactly `https` or `http` from the verified
  incoming connection. Never pass a client's arbitrary proto header unchanged.
- Replace `X-Forwarded-For` with the actual client address, or append the verified
  connecting peer at each trusted hop. Never forward an unsanitised client list
  without recording the actual peer.
- Preserve the intended public `Host`; forwarded-host trust is not enabled.
- Keep all trusted hops explicit. XFF accepts literal addresses, not hostnames or
  address-plus-port strings. The chain is bounded to 32 hops and 4096 characters.

`TrustedProxyMiddleware` runs before Django's security middleware and application
quotas. It strips untrusted forwarding metadata. For trusted peers it selects the
rightmost untrusted address, ignoring any attacker-supplied prefix to its left.
Missing/malformed/ambiguous trusted metadata returns JSON HTTP 400. A chain
containing only trusted addresses is rejected rather than pooled into one quota.

Anonymous auth quotas and the signup throttle use this verified client address.
Account-specific login throttles and MFA protections remain unchanged. The actual
socket peer in `REMOTE_ADDR` is never overwritten. Explicitly trusted proxy
requests cannot enter the anonymous local-development workspace.

In proxy mode, Django's `SECURE_PROXY_SSL_HEADER` is enabled only behind that
sanitiser. HTTPS redirects, secure cookies and CSRF checks remain enabled in
production. Same-origin requests need no extra trusted origin; cross-origin
browser origins must be explicitly configured. Production trusted origins require
HTTPS and reject wildcard/path/credential/query/fragment forms.

## Production MFA key startup gate

Production (`COMPLIANCE_ENV=production`) requires both the existing Django secret
and a valid `MFA_ENCRYPTION_KEY`. Settings loading fails before WSGI/ASGI can serve
requests if the MFA key is missing or rejected by Fernet. The failure message never
includes the supplied key, and production does not fall back to a development key.

Provision a persistent Fernet key through the deployment's selected secret
mechanism. Do not regenerate it on every restart or replace an existing key
without an explicit migration/recovery plan: existing enrolled MFA secrets need
their original encryption key. Development retains its existing local key file.

`python manage.py check_security_config --production` remains a separate release
check. It now also rejects inconsistent proxy-header settings or a proxy middleware
ordered after a security consumer. A valid check does not prove that the external
proxy strips headers correctly or that network/TLS/storage controls are deployed.

## Targeted verification

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py check_security_config
python manage.py test tests.test_proxy_security tests.test_source_integrity tests.test_security tests.test_accounts --noinput --verbosity 2
python manage.py test tests.test_catalogue_controls --noinput
```

The full backend suite remains deferred. Local and Git-export byte checks do not
claim a clean Linux full-suite result or production penetration-test approval.

Recorded results on 10 December 2026:

- Final proxy/source/startup/account/security run: 55 tests passed in 38.007 seconds,
  including 22 new regression tests and explicit WSGI/ASGI startup rejection.
- Catalogue regression: 16 tests passed in 37.399 seconds.
- Django system checks passed; migration dry-run reported no changes.
- Development security configuration check passed. A separate complete production
  configuration probe with disposable fictional secrets also passed.
- All 63 staged source originals matched the existing manifest and retained those
  hashes after clean Git exports with `core.autocrlf=true` and `false`.
- Code/attributes whitespace checks passed. Original archived whitespace is
  preserved as evidence and is not reformatted to satisfy style checks.

Logs: `var/proxy-source-startup-final-v2.log`,
`var/source-integrity-catalogue-regression.log`; byte-check receipt:
`var/source-integrity-proxy-validation.json`. No commit, push, deployment or full
suite was performed.
