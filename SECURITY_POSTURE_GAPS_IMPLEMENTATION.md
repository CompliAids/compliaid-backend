# Security & posture: four-gap implementation

Completed locally on 31 December 2026. No commit, push, production deployment,
customer DNS change or cloud permission change was performed. AI remains paused.

## Delivered

1. **FY-aware collection history.** Domain/AWS history endpoints and latest-run
   summaries now apply `audit_year` before ordering/limiting. The shared frontend
   supplies the selected year to these endpoints and labels history scope.
   Observation year means the UTC year in which collection was requested. Asset
   inventory and connection authority remain workspace-wide.
2. **AWS declaration linkage.** ProviderConnection has an optional native asset
   relationship. Creating a connection from a declaration checks tenant/kind;
   successful STS authorisation must match the declared account. Directly
   authorised connections create/reuse the matching account declaration. Claim
   status derives from matching connected records, so disconnect removes verified
   authority unless another active connection remains. The UI shows declarations
   and opens their connection wizard. Disconnected records remain historical;
   reauthorisation can create a fresh connection.
3. **Explicit domain revocation.** A native owner/admin can revoke with CSRF,
   current revision and a reason. It clears verified authority, stops schedules,
   rotates the DNS proof, cancels active jobs and prevents old jobs from
   publishing/retrying. Historical observations/evidence remain available for
   inspection. Reverification uses the new proof and never implicitly restarts
   scheduling. A record of the actor/action is retained in workspace audit events.
4. **Live-rule integration.** Workers normalise domain observations into EXT-01,
   EXT-02 and EXT-03, and AWS observations into AWS-01 plus AWS-04 per observed
   trail. The same existing evaluator is reused; public uploaded snapshots still
   cannot claim live provenance. Account-level S3 Block Public Access and
   CloudTrail management-event selector reads are added to live collection.
   Missing/advanced/ambiguous selectors remain Unknown; denied reads remain
   Unavailable and reduce collection coverage. Known misconfigurations remain
   findings for review. Live results are stored/displayed alongside original
   observations and travel through the normal private evidence processing queue.
   No control is automatically approved.

Migration `backend/migrations/0045_posture_authority_links.py` was applied to the
normal local database and the disposable acceptance database. It adds nullable
fields and backfills existing connected AWS accounts without provider access.
A pre-migration SQLite backup was created at `var/posture-before-0045.sqlite3`.
No customer records were deleted. Django reports no pending model migrations.

## Verification

| Check | Result | Receipt |
| --- | --- | --- |
| Backend posture/asset/AWS/snapshot regression and gap suites | 72 passed | `var/posture-gaps-backend-final.log` |
| Additional conservative selector-normalisation check after final refinement | 3 passed (overlapping tests) | `var/posture-gap-normalisation-final.log` |
| Frontend typecheck and production build | Passed | `var/posture-gap-build.log` |
| Full browser suite | 77 passed, 4 intentionally skipped AI tests | `var/posture-gaps-full-browser-final.log` |
| Real Django/browser acceptance | 8 passed, 1 intentionally skipped AI test | `var/posture-gaps-live-final.log` |
| New real HTTP posture acceptance | 1 passed | `var/posture-gaps-live-new-test.log` |
| Django checks, migration drift and targeted whitespace checks | Passed | Commands run locally |

Backend gap tests cover mismatched/foreign AWS declarations, disconnect-derived
status, upgrade linkage, revoked in-flight publication, disabled schedules,
challenge rotation, historical result retention, viewer/cross-tenant denial,
year separation, local domain/AWS evaluation and evidence processing. Provider
responses in these tests are simulated. Browser fixtures verify the new controls,
FY propagation, outcome rendering and historical inspection after revocation.

The real acceptance runs used a separately marked disposable database/API on
8766 and frontend on 3100, captured mail and the actual worker/evidence pipeline.
An initial run was blocked before any signup/upload by the existing isolation
marker guard: the production Next.js build had its normal API rewrite baked in.
The isolated frontend was restarted in development mode with its own API target,
the marker was verified, and acceptance passed without relaxing the guard.

The full browser run also found one stale notification test using the superseded
checkbox form. It now operates the existing switch and retains the exact
`false` boolean request assertion. The final full browser run passed.

## Remaining live-environment boundary

Real AWS and customer-domain collection are not claimed. The local environment
still needs a company-controlled verified hostname and an approved AWS collector
principal/customer role for provider acceptance. Existing customer IAM roles
must review/redeploy the read-only template additions
`s3:GetAccountPublicAccessBlock` and `cloudtrail:GetEventSelectors`; the app
cannot and does not grant itself these permissions. Missing permission fails
closed to incomplete coverage. A TLS/HEAD observation is not a vulnerability
scan or penetration test, and a passed selected posture check is not legal
compliance or proof of complete estate coverage.

Normal local app: http://127.0.0.1:3000/security
