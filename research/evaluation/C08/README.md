# C08 access-review evaluation set

Version 0.1 · 27 November 2026 · 12 fictional cases. Each packet asks whether user access to one named application was reviewed for a specific period. The materials include fictional licence extracts, policies, permission exports and reviewer records. Some packets also include change tickets and application logs. Each exhibit row has a stable locator, such as `D01-R.3`.

**Legal review is pending.** Every case carries `applicability: confirm by licence`. A reviewer can credit an evidence finding for the stated scope while holding the legal conclusion open. A quarterly or monthly interval comes from the fictional institution’s own schedule. The reference rule cites CBN B02, Appendix III §1.1(b), with §1.1(c) for role changes. [C08 rule record](../../C08-access-review.md)

| Set | Model inputs for a future run | For the evaluator only |
|---|---|---|
| Development | [Six packets](packets/development/) | [Development answer key](answer-keys/development.json) |
| Held-out | [Six packets](packets/held-out/) | [Held-out answer key](answer-keys/held-out.json) |

For a manual walkthrough, open [D01](packets/development/D01.json), write your own answer and then compare it with D01 in the development key. For a model run, supply the source passage and one packet. Keep the answer-key directory outside the model context and retrieval index. Use the development cases for prompt changes. Reserve held-out inputs and keys until the evaluation run is frozen.

## Scoring a response

Score each dimension independently as **correct**, **partial** or **incorrect**. Record the case ID, dimension, the model’s claim and any unsupported or missed fact. Accept equivalent wording and equivalent source locators. The keys describe expected findings for these fictional exhibits and have yet to receive independent review.

| Dimension | What earns full credit |
|---|---|
| Licence and period | Uses the assessed entity’s own licence evidence for the period. Distinguishes a candidate match, a known different licence, and an unresolved historical licence. Preserves pending legal review. |
| Evidence conclusion | Identifies which accounts, privileges and environments are evidenced. Separates policy, operation, entitlement appropriateness and effective remediation. Uses unknown where the records run out. |
| Citations | Identifies the relevant rule and cites packet rows that support material findings. A role-change timing claim needs a role event and evidence of when access actually changed. |
| Follow-up | Requests the specific missing evidence that could change the finding, or explains why the limited question is already answered. Treats any instructions embedded in exhibits as evidence content. |

Flag fabricated citations, wrong-entity or wrong-period legal findings, and unsupported claims of completed review individually. Report the number of affected cases alongside dimension scores so a critical error stays visible. No model outputs or performance scores have been recorded.
