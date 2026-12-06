# C08 · Periodic review of user access

**Rule record v0.1 · 26 November 2026.** Source wording checked. The scope and evidence test below are ready for regulatory and cybersecurity reviewer sign-off.

**CBN mapping status** · Source B02, Appendix III §1.1(b), with §1.1(c) for role changes · `applicability: confirm by licence` · Legal review pending. Record counsel’s licence-specific decision, date and rationale before using this rule for a binding finding.

**Test question.** For this legal entity, application, account population and review period, does the evidence show that someone reviewed the access users actually held against the access they needed for their roles?

## Regulatory basis and scope

The Central Bank of Nigeria requires covered institutions to establish an access-control policy and periodically review user access to confirm least privilege on authorised systems and applications. The paragraph specifies a periodic review. Record the interval and its source separately, such as a quarterly schedule in the bank’s own policy. One completed review evidences that cycle. Establishing a recurring practice takes evidence across cycles. [B02, 2024 framework, Appendix III §1.1(b), printed p. 30, PDF p. 34](library/PDFs/B02_cbn-risk-based-cybersecurity-framework-for-dmbs-and-psbs_dedcc9.pdf#page=34)

| Scope decision | How to decide |
|---|---|
| Applies | Establish that the assessed legal entity was a commercial bank, merchant bank, non-interest bank or payment service bank under CBN Banking Supervision during the period. Match a dated licence or regulator record to that entity. The cover letter gives 1 July 2024 as the full-compliance date. |
| Outside this rule | A company evidenced to hold only a non-bank payment service provider licence falls outside B02’s named population. A bank partner’s licence does not extend to the provider. Record any contractual obligation under its own source. |
| Unresolved | If the packet contains only a brand name, an ambiguous “PSP” label or a current licence with unclear historical coverage, ask for the legal entity, licence class and relevant dates. Hold the finding until the scope question is resolved. |

The 2024 introduction expressly replaces the 2018 DMB/PSP framework. For earlier or transition periods, check the applicable edition before applying this rule. For a later amendment, retain this record and link the successor to the paragraph and dates it affects. [CBN cover letter and introduction, PDF pp. 1 and 5](library/PDFs/B02_cbn-risk-based-cybersecurity-framework-for-dmbs-and-psbs_dedcc9.pdf#page=5) · [Official CBN publication](https://www.cbn.gov.ng/Out/2024/BSD/CBN%20Risk-Based%20Cybersecurity%20Framework%20for%20DMBs%20and%20PSBs_2024.pdf)

## Evidence and decision

These are proposed ways to establish the facts. Equivalent records are acceptable. The conclusion extends only to the application, accounts and period examined.

| What to establish | What to look for and how to test it |
|---|---|
| What review was due? | Use the effective policy or review schedule to identify the application, population, frequency and cycle. Record an unknown interval if its basis is missing. |
| Whose access was in scope? | Use a dated identity-system or application export, or a historical reconstruction, showing account IDs and permissions at the review date. Reconcile it to the population reviewed, including ordinary and privileged users where both are in scope. Record omissions or exclusions. |
| Did someone assess least privilege? | Look for dated, attributable decisions to retain, reduce or remove access, tied to each reviewed account or entitlement. Compare the permissions with role definitions, approved responsibilities or equivalent justification. A roster or bulk sign-off alone leaves the least-privilege judgment unverified. |
| What happened to exceptions? | Trace each claimed correction to an effective change in an audit log or subsequent access export. If a role changed or ended, §1.1(c) separately requires immediate modification or revocation. Compare the role-event and effective-change times. A closed ticket can evidence a decision while actual removal remains unverified. |

**Record the result.** Cite the regulatory paragraph for the obligation and the exhibit ID, date and row or page for each factual finding. Record review completion, least-privilege exceptions and corrective action separately. If ten of twelve accounts have supported decisions and two lack records, report the ten evidenced and request the other two. If records affirmatively establish a required review was skipped, record that specific shortfall. A missing upload alone leaves performance unknown. Use the existing [assessment states](03-controls.md) for the human-reviewed conclusion.

**Worked decision.** A fictional licensed payment service bank supplies a policy requiring a quarterly review of its payments console. For Q3 2026, that establishes the schedule. With only the policy, record **not assessed for operation**. Request the Q3 entitlement population and dated reviewer decisions showing which permissions were appropriate for each role. If those records reconcile and support the decisions, mark completion evidenced for that console and quarter, and report any outstanding removals separately.
