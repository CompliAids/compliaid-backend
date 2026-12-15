# Detached audit signatures and external DPCO countersignatures

Navigation update, 14 December 2026: [reviewer-owned engagement context and invitation deep links](ENGAGEMENT_CONTEXT_API.md) resolve the exact report/handoff without manual IDs. Existing acceptance, MFA, report-only scope and signing prerequisites are unchanged.

Implemented API-only, 11 December 2026. This adds actual Ed25519 signing and verification to the existing human-approved audit-pack workflow. It does not equate an existing approval or SHA-256 checksum with a digital signature. It does not change source mappings, assessment findings, legal applicability, remediation outcomes or Met decisions.

## Security and trust contract

The signer owns the private key. Django stores only the public key, proof-of-possession challenge, signed statement, signature and audit metadata. There is no server-held signing private key, automatic signature, typed-name substitute or private-key upload API. Registration needs a signature proving possession of the corresponding private key. A fingerprint can belong to only one account, including after revocation.

Every enrolment/signing request requires a verified active account, enabled MFA, recent authentication and CSRF. A signature challenge is tied to the exact user, session, MFA revision, purpose and optional delegated engagement, expires after five minutes and is single use. Twenty challenge requests per user in five minutes and ten active keys per account are the current bounds. Changing accounts, sessions, MFA revision, keys, report scope, archive bytes, manifest, parent signature or reviewed external identity prevents reuse.

These are **application-level detached signatures**, not a qualified-certificate/PKI service, PAdES/PDF signature, external timestamp authority, regulator filing, verified DPCO registry integration or legal-validity determination. Cryptographic verification proves that a private key signed particular bytes. Account identity and human-reviewed role/accreditation claims remain separate. The internal signer is the independent account that approved the report; this does not by itself verify a DPO appointment or professional designation. Legal recognition and actual reviewer accreditation remain pending professional review.

## What is signed

Stage 1 signs a canonical UTF-8 JSON statement that pins:

- Report and workspace IDs, the immutable report snapshot SHA-256 and signer identity.
- Audit-pack ID, original ZIP SHA-256, byte size and manifest SHA-256.
- Signing-key fingerprint, algorithm, purpose, random challenge ID and server-observed issue/expiry times.
- The signer's reason and explicit statement that the exact pack and its limitations were reviewed.

Stage 2 pins those same values **and the SHA-256 of the internal signature envelope**, the report-bound handoff ID and the customer's reviewed external identity record. It cannot be transplanted onto a different report, archive, internal signature or engagement. Server-observed times are not an independently trusted timestamp.

The ZIP is never modified after signing. Signatures are exported as a separate JSON proof alongside the original ZIP, avoiding self-referential archive hashes. The canonical encoding is the implementation's sorted-key compact UTF-8 JSON, not a claim of RFC 8785 conformance. Clients should sign the supplied `signing_bytes_base64` bytes rather than inventing their own JSON serialization.

## API routes

Use existing account sessions, CSRF and `X-Workspace-ID` for report routes. Account-key routes do not require workspace membership. No endpoint accepts a bearer invitation credential.

| Method | Route | Authority and purpose |
|---|---|---|
| POST | `/v1/auth/signing-keys/challenges` | MFA/recent account: prove possession of a new public key |
| GET/POST | `/v1/auth/signing-keys` | List own public keys / complete enrolment proof |
| POST | `/v1/auth/signing-keys/{key_id}/revoke` | Revoke own key, invalidate pending key challenges |
| POST | `/v1/reports/{report_id}/signatures/challenges` | Prepare an exact internal or external signing statement |
| GET/POST | `/v1/reports/{report_id}/signatures` | Inspect scoped signature status / submit signed challenge |
| POST | `/v1/reports/{report_id}/signatures/{signature_id}/revoke` | Native customer owner/admin revokes an attestation |
| GET | `/v1/reports/{report_id}/signatures/export` | Permission-checked detached proof export |
| GET/POST | `/v1/reports/{report_id}/dpco-handoffs` | Native reviewers inspect; owner/admin creates a report-only invitation |

### 1. Enrol a signer-controlled key

```json
{"public_key":"<base64 raw 32-byte Ed25519 public key>","label":"My audit signing key"}
```

POST this to the key-challenge endpoint. The response includes `challenge_id`, `payload`, `payload_sha256`, `signing_bytes_base64` and `expires_at`. Review the payload and sign the decoded bytes locally. Complete enrolment with:

```json
{"challenge_id":"<UUID>","signature":"<base64 64-byte signature>","acknowledge_signing":true}
```

POST that to `/v1/auth/signing-keys` using the same account/session. Save the returned public `id` and `fingerprint`. Private keys must never be sent to the API, copied into source control, put in environment settings or embedded in logs. Revoked or obsolete-MFA keys cannot be reactivated; enrol a fresh key.

### 2. Sign the approved internal pack

First complete the existing independent report approval and generate its audit ZIP. The internal signer must be the exact named report approver and remain independent of all report-excluded actors. Signature issuance and submission recheck the approval hash, current report support, original ZIP bytes, archived manifest, cited evidence security state and regulatory source bytes. Existing source/currentness limitations in historical reports remain limitations; a signature does not waive them or turn a source into a newly approved legal instrument.

POST a report challenge:

```json
{
  "key_id":"<own registered key UUID>",
  "reason":"Reviewed this exact pack and the outstanding findings and limitations",
  "acknowledge_limits":true
}
```

Sign the returned bytes locally, then submit `challenge_id`, `signature` and `acknowledge_signing: true` to the report's `/signatures` endpoint. Only one internal signature may be attached to a report. Challenges and signatures have database uniqueness/fencing protections. A revoked internal signature requires a new reviewed report snapshot; an old signature is not overwritten or silently replaced.

This signature is an attestation to a bounded historical pack, not a statement that all findings passed. A pack may correctly contain missing evidence, remediation gaps and pending legal applicability.

### 3. Invite an independent external DPCO account

After internal signing, a native customer owner/admin with MFA and recent authentication can POST:

```json
{
  "grantee_user_id":42,
  "expires_at":"<future offset-aware ISO timestamp within 90 days>",
  "identity":{
    "name":"Reviewer name",
    "organisation":"DPCO organisation",
    "accreditation_reference":"Customer-reviewed accreditation reference",
    "verification_reference":"Reference to the customer's verification record"
  },
  "reason":"Review this exact signed audit pack",
  "acknowledge_identity_review":true
}
```

The account ID must identify an existing active verified external account. It cannot be platform staff, a current native member of this customer workspace, the internal signer or a source/report-excluded actor. Accreditation fields are recorded **customer-reviewed claims**, not an automatically verified accreditation. Unknown accounts must first register/verify through the existing account flow; there is no anonymous signing link or unsolicited account creation.

The response returns a handoff ID, the offered access grant, its expiry/revision, recorded identity, acceptance endpoint and email-outbox status. At most 100 handoffs may be created for one report. This reuses the existing explicit partner-engagement acceptance and revocation workflow. It does not create customer workspace membership.

The grant carries only report/signature permissions plus the read/download permissions required by that exact approved pack's annexes. A separate signing-handoff fence restricts it to **that report**, its verified original ZIP and its signature endpoints; having annex permission bits does not expose standalone assessments, documents, evidence, jobs or other reports—even another report over the same source assessments. The external account sees only the internal signature and its own countersignature, not another external reviewer's identity/proof.

Existing restrictions on sensitive privacy operational-record annexes remain: this milestone refuses external handoff of a report containing them. A separately designed and approved privacy scope is required before those records can be shared through this workflow. Source/document annex permission checks otherwise remain in force.

### 4. Accept, download, inspect and countersign

The invited account signs in, completes MFA and accepts through the existing `/v1/access-grants/{id}/accept` endpoint with `{"base_revision":1}`. This rechecks customer authority and the internal signature. Subsequent review requests include both `X-Workspace-ID` and `X-Access-Grant-ID`. An offer, expired/revoked grant, disabled account/MFA, changed customer authority, closed workspace, revoked internal signature/key or withdrawn report cannot grant access.

Download the original ZIP using `/v1/reports/{report_id}/export/download`. The server records that the invited engagement downloaded bytes matching the internal archive hash. This is a download receipt, not proof that a human read or understood the contents. A countersigning challenge cannot be requested before this download.

After reviewing the pack and verifying its hashes/limitations, POST:

```json
{
  "key_id":"<external reviewer's own registered key UUID>",
  "handoff_id":"<handoff UUID>",
  "reason":"Reviewed the exact archive and the prior internal attestation",
  "acknowledge_limits":true
}
```

Sign locally and submit the signature to the same report `/signatures` route under the accepted engagement. The envelope binds the prior signature and exact external identity review. Each handoff accepts one countersignature; expiry/revocation, changed evidence or identity, a consumed challenge or a stale session cannot publish a late one. Signing never accepts a report review, changes source/currentness or marks a requirement Met on behalf of the signer.

## Local signing and offline verification utility

From the existing activated Python environment, use `scripts/audit_signing_client.py`. It does not call the network or send any key/signature to an API. It uses encrypted PKCS8 PEM files with an interactive passphrase and refuses to overwrite outputs. Protect the file with the operating system's permissions/Windows ACLs and an appropriate custody/recovery process; this helper is not a hardware-backed key store or managed signing provider.

```powershell
python scripts/audit_signing_client.py generate-key --key var/my-signing-key.pem
python scripts/audit_signing_client.py sign --key var/my-signing-key.pem --challenge var/signing-challenge.json --output var/signature-request.json
```

Save an API challenge response as UTF-8 JSON at `var/signing-challenge.json`. The helper checks its canonical bytes/hash, expiry, purpose and key fingerprint, prints the full statement and requires typing `SIGN` before reading the passphrase. Submit the resulting signature request through the authenticated API yourself. No demonstration private keys are provisioned in the development database by this milestone.

Download the detached export and unchanged ZIP. Verify them with public-key fingerprints obtained independently from the package:

```powershell
python scripts/audit_signing_client.py verify --package var/audit-signatures.json --archive var/audit-pack.zip --trusted-key <INTERNAL_PUBLIC_KEY_SHA256> --trusted-key <EXTERNAL_PUBLIC_KEY_SHA256>
```

The verifier rejects altered statements/signatures/keys, a different ZIP, mismatched report/parent chains, duplicate signatures and untrusted fingerprints. It does not trust keys simply because the untrusted JSON includes them. Preserve trusted public keys/fingerprints out of band. The exported `status`/`status_as_of` is an **unsigned server status observation**, explicitly marked `status_is_signed: false`; it is not a trusted timestamp or offline proof of current revocation/accreditation status. A successful mathematical check does not establish legal acceptance or present authority. Check current permission-protected server status and independent identity/trust sources as appropriate.

## Revocation, history and lifecycle

Key revocation preserves old signature bytes and mathematical verification but makes the current key/chain unusable. MFA revision or signer-verification changes likewise prevent current key use. Revoking an internal signature invalidates the usable countersignature chain and its signing engagements. A countersignature can be revoked by a native customer owner/admin. Existing grant revocation independently stops future external reads and signing; grant expiry does not erase an already recorded signature. Historical metadata is retained, with mathematical validity, key/chain usability and current report-support availability reported separately.

Revoked/unsupported signatures cannot be exported as a newly usable signed package. Withdrawn reports, held/purged evidence or changed support also block current export. Previously downloaded external copies cannot be recalled; a verifier needs current revocation/trust information. Binary purge preserves detached proof metadata but cannot make unavailable originals downloadable. No duplicate original ZIP or new signed ZIP is stored by this feature, so existing hold-aware purge dependencies continue to cover all original content.

Workspace exports include detached signatures, revocations, used public keys, customer-reviewed handoffs and invitation-delivery history. They exclude private keys (never stored) and challenge session bindings. Account/security audit history and workspace access events record enrolment, signing, handoff, download, export, revocation and email delivery outcomes without signing private material. No automatic task or control approval is added.

Coordinated backups contain the new public-proof tables. Restore preparation revokes every restored signing key/signature and grant, consumes pending signing challenges and cancels invitation deliveries, while preserving immutable historical proof. It does not silently re-enable an earlier key or restore a revoked signing authority. Fresh keys and a new independently reviewed report are required after restoration. Existing deletion journals, private-storage restrictions, workspace closure and MFA resets remain authoritative. This schema change means older backups need the existing explicit compatible-version recovery process; no unchecked old-schema restore path is introduced.

## Invitation delivery

Creating a handoff queues one deduplicated invitation email; it does not send mail from the API transaction. No real invitation has been sent as part of implementation. An operator can explicitly run:

```powershell
python manage.py dispatch_signing_invitations --limit 100
```

Optional `--workspace <UUID>` limits the sweep. Delivery obeys existing email incident pauses, rechecks the offer, expiry, active verified account, customer authority and current signed-pack support, and never includes report contents, evidence or private keys. Errors are generic, with a maximum of five attempts and bounded backoff. Delivery is at-least-once if a process crashes after SMTP acceptance but before commit; it is not exactly-once email. There is no bearer token in the email. The message identifies the engagement for an authenticated review client; an invitation is not itself approval or evidence of accreditation.

The customer-facing DPCO review/signing portal and browser key-custody integration are **not built by this API-only milestone**. The existing frontend account/workspace screens do not yet provide that external review client. Real email delivery, identity verification and cryptographic/professional production acceptance remain separate checks.

## Development and targeted checks

```powershell
python manage.py migrate
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests.test_audit_signatures tests.test_access_grants tests.test_reporting tests.test_recovery tests.test_offboarding tests.test_retention tests.test_customer_operations tests.test_security --noinput
```

Tests use fictional accounts/identity claims, ephemeral signer-owned keys, isolated file roots, a test-only scanner and in-memory email. They include an unchanged audit ZIP produced by the existing assessment/report APIs, real Ed25519 verification, report-only external access, read/annex fences, proof enrolment, signature and challenge replay rejection, source/manifest tampering, revocation, expiry, session/MFA changes, the local encrypted-key client, invitation retry/pause behavior and real isolated restore resets. These are targeted regressions, not the full suite, combined manual testing, a PKI audit, professional sign-off or production penetration testing.

Algorithm API reference: [cryptography Ed25519 signing and verification](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/ed25519/).

## Recorded verification, 11 December 2026

- Final affected-workflow run: **207 tests passed** in 148.153 seconds (`var/audit-signatures-final-targeted.log`). This includes 29 signing-specific tests and the added real report/ZIP and isolated-restore integration cases, alongside existing access, reporting, recovery, offboarding, retention, privacy and security checks.
- Final portable-proof output/local-client follow-up: **3 tests passed** in 3.744 seconds (`var/audit-signatures-proof-final.log`). These overlap the targeted run and are not three additional unique scenarios.
- Django system checks and development security configuration passed. Migration drift check reported no missing model changes. Changed tracked files passed whitespace checks.
- Migration `0029_audit_signatures_dpco_handoffs` was applied to the development database. Existing counts for accounts, workspaces, assessments, evidence, organisations, reports, private blobs, MFA devices, operational records and access grants were unchanged. No signing keys, signatures, handoffs or invitation entries were seeded. Receipt: `var/audit-signatures-migration-validation.json`.
- No real invitation/email, production signer key, frontend signing portal, professional accreditation verification, legal approval, commit, push, full-suite run or combined manual test was performed.
