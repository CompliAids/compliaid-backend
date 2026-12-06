# Fictional NDPA/GAID milestone 1 evidence

These are invented development records, not customer records, regulator filings, DPCO certification or legal determinations. Combined manual testing remains deferred.

Before either control can run, a native authorised editor must draft a source package and a different authorised reviewer must publish it through the reviewed-publication API. No real package was approved by the implementation/migration.

publication-draft-input.json is a source-role template only. Replace its editorial placeholders with an actual documented source/date review. Do not approve the placeholders as if a review had occurred. Tests create disposable source approvals using explicitly fictional editor accounts.

| Assessment field | Value |
|---|---|
| entity | Fictional Privacy Company Ltd |
| application | Organisation privacy governance |
| environment | organisation |
| start | 2026-01-01 |
| end | 2026-12-31 |
| control | C06 or C07, matching the selected packet |
| publication_id | An actual published package ID covering this control/period |

Use a separate assessment per packet:

- C06-UHL-complete.json demonstrates a reasoned supplied classification and an earlier one-time NDPC registration acknowledgement covering the assessment. It does not invent annual UHL renewal.
- C06-OHL-complete.json demonstrates annual renewal coverage for the fictional OHL route.
- C07-UHL-complete.json demonstrates a completed audit/workpaper reference, a CAR acknowledgement, dated fictional DPCO licence evidence and a reviewed test schedule.
- C07-OHL-complete.json demonstrates audit completion plus annual OHL renewal, with no CAR upload required for that renewed route.

All facts remain proposals until human confirmation. After confirmation, complete packets should have operation evidenced and no missing-evidence requests, while legal_review remains pending and applicability remains confirm by processing role and designation.

The fictional C07 audit covers 1 October 2025 through 30 September 2026. Completion/filing dates are compared with a fictional explicitly reviewed schedule. These are not representations of the statutory deadlines for an actual organisation. Some assessment dates are future dates relative to fixture creation; no real future activity is claimed.

Useful incomplete/negative variants for the later manual test:

1. Remove registration_receipt from C06: registration remains unknown; the system must not declare the company unregistered.
2. Change a receipt status to payment_only: payment alone does not prove registration/filing.
3. Change registered_name, authority or tier on a receipt: expect a scope/authority conflict.
4. Remove privacy_audit from either C07 packet: filing/renewal can remain evidenced, but audit completion is unknown.
5. Remove dpco_credential from the UHL C07 packet: filing is unverified despite the receipt.
6. Set deadline_review to pending: timing remains unknown, without an automatic late-filing conclusion.
7. Change OHL receipt_type from renewal to initial: initial registration alone does not establish the annual renewal exception.

Retest with revised evidence versions. Do not move the entity, period, established dates, known tier or baseline reviewed deadlines to hide a gap.

See [API, source roles, fact schema and milestone limits](../../../backend/NDPA_GAID_MILESTONE_1_API.md).
