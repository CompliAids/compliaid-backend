# Fictional C14/C15 development packets

These invented records are for testing evidence checks. They are not customer records or legal applicability decisions. Combined manual testing remains deferred.

| Assessment field | C14-complete.json | C15-complete.json |
|---|---|---|
| entity | Fictional Assurance Bank | Fictional Assurance Bank |
| application | Payments Gateway | Payments Gateway |
| environment | production | production |
| start | 2025-07-01 | 2026-04-01 |
| end | 2026-06-30 | 2026-06-30 |
| control | C14 | C15 |

Create a separate assessment for each packet and use the existing authenticated upload/confirmation API workflow. Before confirmation, facts are proposals. After reviewer confirmation, each complete packet should have operation evidenced, no missing-evidence requests, applicability confirm by licence and legal_review pending.

C14 declares a single critical asset, one July-June cycle, three distinct annual activities and four quarterly internal scans. Every exercise has a matching asset-coverage observation and a reconciled zero-finding report. This does not prove institution-wide scope or test quality.

C15 declares one immutable product release at 12:00 on 20 June 2026, an assessment on 18 June and approval on 19 June. Its population snapshot is later on 20 June. It does not claim that one release represents every product change.

For incomplete or negative packets, edit a copy:

- C14: remove both records for EX7. Expect the April-June internal-scan window to be unknown and operation partial. Annual reports do not fill that gap.
- C14: change EX1 collection to failed while keeping finding_count zero. Expect an observed exercise gap; failed collection is not a clean assessment.
- C14: change EX3 assessor_role to internal. Expect an observed exercise gap for the third-party penetration-test evidence.
- C15: remove release_signoff. Expect unknown sign-off and a targeted evidence request.
- C15: move release_signoff to 21 June. Expect an observed timing gap; the deployment date must not move to hide it.
- C15: change an approval's release_version. Expect a scope conflict rather than reuse of another build's evidence.

Use new evidence versions when submitting fixes. Earlier runs remain pinned to their original findings and citations.

See [batch definitions and API contract](../../../backend/CONTROL_BATCH_2_API.md).
