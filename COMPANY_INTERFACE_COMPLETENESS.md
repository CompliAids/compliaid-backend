> Current document pipeline: antivirus support has been removed. See [ANTIVIRUS_REMOVAL.md](ANTIVIRUS_REMOVAL.md). Older scanner-specific steps below are superseded.

# Complete company interface from the supplied HTML

The company UI now carries over the actual supplied HTML layouts and interaction code. It is the default company experience. Settings and the external DPCO portal continue to use their existing implementations. The frame is isolated from authentication and backend writes; it deliberately uses the source example workspace to make every frontend state inspectable. The top bar identifies this clearly.

## Screens and interactions carried over

| Area | Frontend coverage |
| --- | --- |
| Overview | Four interactive KPI cards, owner checklist, period-tagged upload entry, activity, workflow guide |
| Company onboarding | Five stages, organisation details, obligations, integration selection, people/files, review, session draft/resume |
| Compliance workflow | Full illustrated stages, assessment action, evidence collection and handoff navigation |
| Controls | Framework/source badges, count filters, search, actual pagination, detailed slide-over, owner assignment, separate risk dimensions, evidence, approval and inline remediation states |
| Security & posture | External asset cards, ownership and cadence UI, domain/asset claim drafts, DNS/TLS/HTTP observations, AWS hybrid findings, automation/framework reuse, schedules/history, integration instructions, interactive risk matrix |
| Integrations | Full connected/available catalogue layout, seven-stage AWS wizard, provider permission/scope/discovery/sync/review screens; live AWS setup opens the existing backend-connected page |
| Regulatory radar | Category/search filters, structured impact cards, assessment and task creation |
| Evidence vault | Period filters, fingerprints, pre-check summaries, full inspection dialog, error states and corrective actions |
| Upload | Single/bulk tabs, target control/period, real local browse/drop staging, fingerprints, queue/removal, pending processing; separate example bulk results with clean/flagged states and per-file inspection |
| Remediation | Four-column board, task creation, owners/priorities/control links and local movement |
| Audit pack | Document selection, draft DPO attestation and signature appearance, external-firm/email/cover-note fields, transmission review, filing register layout |
| Help | Full help cards, searchable FAQ, workflow guide, strategic brief and interactive economic calculator |
| Header/sidebar | Audit period selector, notifications, collapse/mobile navigation, existing Settings and DPCO handoff, sign-out |

HR is removed. Every non-AWS provider is Coming soon and cannot start authorization. No frontend action claims to send a real invitation, issue a certificate, scan a user-selected file or grant cloud access. For real uploads, collection, approvals and dispatch, use Open connected workspace. The connected experience retains the backend work completed previously and its native permission checks. Its navigation stays in connected mode until View complete company interface is selected.

## Technical boundary

The reference interaction runtime is mounted through an opaque-origin sandboxed srcDoc frame. It receives no user identity, cookies, AWS credentials or API keys. CSP blocks fetches and form submission. The message bridge accepts only fixed routes, explicit sign-out and bounded onboarding drafts. Selected files stay inside the frame and are never automatically transmitted. Example control IDs are deliberately not mapped to production assessment IDs.

Tailwind styles are compiled locally; the runtime CDN script is removed. CSS rebuilds during npm run build. The generated interface is frontend/public/workflow-ui/company.html; the source adaptation script is scripts/build_company_interface.py. To regenerate, pass the original HTML path to that script and run npm.cmd --prefix frontend run build:company-ui.

## Validation

- All company view render functions and four security tabs have runtime checks.
- Settings/DPCO routing, non-AWS integration blocking, local-file SHA-256, pending pre-check state, local draft messaging, actual pagination and draft-only audit dispatch have focused tests.
- Browser inspected the complete overview, controls, detail drawer, single/bulk upload modal and six-file staged queue.
- TypeScript passes. All 16 frontend unit tests pass, including 8 focused interface checks. Production build output is in var/company-interface-build.log; frontend test output is in var/company-interface-frontend-tests.log.
- No claim is made that the full source UI has already been wired to the existing API. That work is explicitly separated from completing the requested frontend.
