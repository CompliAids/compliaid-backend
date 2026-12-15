"""Prepare a read-only lawyer/DPCO handoff; never create legal approvals."""
import json
from pathlib import Path
import subprocess
from django.utils import timezone
from django.core.management.base import BaseCommand, CommandError
from backend import review_pack, service, evidence, rules

WORKFLOW='''# Review workflow and acceptance record

Preparation date is not a legal effective date. Every legal decision in this pack is pending. No actual reviewer, organisation scope, deadline or approval has been invented.

1. Confirm the engagement: reviewer identity/qualification, exact entity, licence/processing role, activities, territories, assessed period, conflicts and independent checker. If no customer scope is selected, return general mapping advice only.
2. Verify operative source editions against the full originals and current primary publications. Record source URL, retrieval date, hash, exact clause/page, partial amendments, commencement, supersession and any conflicting circulars. Existing archived research alone does not establish currentness.
3. Resolve the held-issues log. Review OCR against the original page image; keep the original bytes and a separately attributed transcription. Record any lawful full-standard access. Supporting methods, voluntary baselines, proposals and direct duties must remain distinct.
4. Review each requirement separately in requirement-review.csv or review-decisions.json. State scope, interpretation, thresholds, exceptions, clock trigger, deadline, evidence sufficiency, conditions and rationale. An unresolved issue stays pending; not-applicable needs a scoped reason.
5. Review the fictional example and audit-pack format checklist. Identify missing context, overstatements, redaction concerns and professional reporting requirements. The example is not a saved/approved run and does not exercise security, publication or upload gates.
6. Return the completed sheets, marked-up authoritative clauses and signed/adopted opinion through an agreed secure channel. Preserve the original manifest; separately hash the returned files. An edited return is a new artifact, not an unchanged issued pack.
7. The project owner verifies the reviewer and scope, records the actual professional advice, and translates corrections through existing APIs. POST /v1/library/publications creates an editorial draft; a different authorised reviewer publishes a reviewed package. Existing plan-item applicability APIs retain their current supported outcomes: no new legal approval capability is claimed by this pack. See engineering/PLANNING_API.md and engineering/NDPA_GAID_MILESTONE_1_API.md for exact routes/contracts.
8. Reassess against the new source version where needed; preserve old runs and dates. Independent run/requirement review and human Met approval remain separate. Use existing /v1/reports review/export APIs only for genuinely created reports and permission-checked evidence; do not import this review pack as an approved audit pack.

Item 9 acceptance remains open until actual attributable source review, scope-specific applicability/interpretation, deadline decisions, professional pack feedback and release approval are recorded. Provider selection/collectors, AI analyst work, combined manual testing and deployed acceptance remain deferred. No email, grant, filing or external publication is performed by this command.
'''

AUDIT_CHECKLIST='''# Audit-pack format feedback

PENDING PROFESSIONAL REVIEW. This is a checklist, not an approved audit pack.

The production exporter in backend/reporting.py uses audit-pack/1 with report.json, summary.txt, remediation.json, plans.json, optional requirements/record annexes, sources/index.json, sources/publications.json where present, evidence/index.json, hash-named originals, assessment snapshots and manifest.json. That exporter requires genuine current approval and permission checks; this separate review handoff does not bypass it.

Please record feedback on:

- Scope: exact entity, licence/processing role, service, environment, periods, selected requirements, populations and exclusions.
- Source: original edition bytes/hash, URL/date, operative clause, source corrections, publication history and unreviewed OCR labels.
- Evidence: provenance, locator, timestamps/time zones, completeness, contradictory records, redactions and distinction between design and operation.
- Decisions: machine findings versus independent human sign-off, evidence sufficiency, legal applicability and Met. Check language against overclaiming certification.
- Gaps: missing/unverified evidence versus observed failure, owners/deadlines, retest evidence, historical findings and independent closure.
- Integrity/disclosure: byte hashes are not signatures; require any further chain-of-custody, retention, professional working papers, recipient restrictions or engagement-specific report format.

Reviewer / qualification / reviewed artifact and hash / scope / feedback / conditions / professional release opinion / date / independent check: TO BE COMPLETED.
'''

def specimen():
    source=review_pack.library.ROOT/'fixtures/catalogue/C05-transfer_basis.json'
    data=source.read_bytes(); rows=json.loads(data); common=rows[0]
    case={k:common[k] for k in ('entity','application','environment')}
    case.update(control='C05',requirement_key='transfer_basis',start='2026-06-01',end='2026-06-30')
    _,extracted=evidence.extract(source.name,data,case)
    version='fictional-fixture:'+service.digest(data)
    available={(version,loc) for loc,_ in extracted}
    facts=[rules.validate_fact(dict(json.loads(body),version=version,locator=loc),case,available) for loc,body in extracted]
    full=rules.evaluate(facts,'C05',case)
    partial=rules.evaluate([r for r in facts if r['kind']!='transfer_onward_basis'],'C05',case)
    record=dict(schema='fictional-rule-walkthrough/1',fixture_sha256=service.digest(data),case=case,rule_version=rules.version('C05'),
        fictional=True,legal_review='pending',human_confirmation=None,run_id=None,assessment_signoff=None,Met='not_assessed',
        notice='Pure rule diagnostic over fictional unconfirmed input. Not a saved run, legal approval, genuine report or approved audit pack. No upload/quarantine/auth/publication gates are exercised.',
        complete_packet_findings=full,missing_onward_basis_findings=partial,source_passage_ids=review_pack.source_roles('C05'))
    return {'specimens/fictional-transfer-evidence.json':data,'specimens/fictional-rule-walkthrough.json':json.dumps(record,ensure_ascii=False,indent=2).encode()}

class Command(BaseCommand):
    help='Prepare a source/control review pack with every legal decision pending; reads global library data only.'
    requires_migrations_checks=True
    def add_arguments(self,parser):
        group=parser.add_mutually_exclusive_group(required=True)
        group.add_argument('--output',type=Path,help='New empty directory; matching ZIP must not already exist')
        group.add_argument('--snapshot-only',type=Path,help='Write an intermediate JSON input for the optional PDF renderer')
        parser.add_argument('--as-of',default=timezone.localdate().isoformat())
        parser.add_argument('--brief',type=Path,help='Optional rendered PDF with matching .binding.json from the renderer')
        parser.add_argument('--lawyer-content',action='store_true',help='Include substantive clauses, proposed applicability and legal questions for all 29 controls')
        parser.add_argument('--lawyer-document',type=Path,help='Rendered substantive PDF with matching snapshot/PDF/exhibit binding')
    def handle(self,*args,**opts):
        try:
            snapshot,attachments=review_pack.collect(opts['as_of'])
            root=Path(__file__).resolve().parents[3]
            git=['git','-c','safe.directory='+root.as_posix()]
            try:
                commit=subprocess.check_output(git+['rev-parse','HEAD'],cwd=root,text=True,stderr=subprocess.DEVNULL).strip()
                dirty=bool(subprocess.check_output(git+['status','--porcelain'],cwd=root,text=True).strip())
            except (OSError,subprocess.CalledProcessError): commit=None; dirty=None
            snapshot['code_reference']=dict(commit=commit,working_tree_dirty=dirty)
            snapshot['engineering_input_hashes']={p.relative_to(root).as_posix():service.digest(p.read_bytes()) for p in sorted((root/'backend').glob('*rules.py'))}
            snapshot['engineering_input_hashes'].update({p.relative_to(root).as_posix():service.digest(p.read_bytes()) for p in [root/'backend/catalogue_contracts.py',root/'backend/privacy_sources.py',root/'backend/control_registry.py',root/'research/03-controls.md',root/'research/library/sources.json']})
            if opts['lawyer_content']:
                from backend import lawyer_review
                snapshot['lawyer_review']=lawyer_review.assemble(snapshot)
                snapshot['engineering_input_hashes']['backend/lawyer_review.py']=service.digest((root/'backend/lawyer_review.py').read_bytes())
            if opts['snapshot_only']:
                path=opts['snapshot_only']
                if path.exists(): raise evidence.Invalid('Snapshot already exists; use a new versioned path')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),encoding='utf-8')
                self.stdout.write(str(path)); return
            extra={'WORKFLOW.md':WORKFLOW.encode(),'AUDIT_PACK_FORMAT_REVIEW.md':AUDIT_CHECKLIST.encode(),**specimen()}
            if opts['lawyer_content']:
                from backend import lawyer_review
                extra['LAWYER_REVIEW.md']=lawyer_review.markdown(snapshot['lawyer_review'])
                extra['LAWYER_REVIEW.json']=json.dumps(snapshot['lawyer_review'],ensure_ascii=False,indent=2).encode()
            for name in ('CATALOGUE_COMPLETION_API.md','CONTROL_LIFECYCLE_API.md','NDPA_GAID_MILESTONE_1_API.md','PLANNING_API.md','REPORTING_API.md','ACCESS_GRANTS_API.md'):
                extra['engineering/'+name]=(root/'backend'/name).read_bytes()
            for name in ('01-source-register.md','02-applicability.md','05-source-verification.md','CURRENT-EDITIONS.md'):
                extra['historical-research/'+name]=(root/'research'/name).read_bytes()
            if opts['brief']:
                pdf=opts['brief'].read_bytes(); binding=json.loads(opts['brief'].with_suffix('.binding.json').read_text())
                if not pdf.startswith(b'%PDF-') or binding['snapshot_sha256']!=service.digest(service.canonical(snapshot).encode()) or binding['pdf_sha256']!=service.digest(pdf):
                    raise evidence.Invalid('Brief bytes or source snapshot differ; render a new matching brief')
                extra['reviewer-brief.pdf']=pdf; extra['reviewer-brief.binding.json']=json.dumps(binding,indent=2).encode()
            if opts['lawyer_document']:
                if not opts['lawyer_content']: raise evidence.Invalid('Use --lawyer-content with a substantive lawyer document')
                path=opts['lawyer_document']; pdf=path.read_bytes(); binding=json.loads(path.with_suffix('.binding.json').read_text())
                if not pdf.startswith(b'%PDF-') or binding['snapshot_sha256']!=service.digest(service.canonical(snapshot).encode()) or binding['pdf_sha256']!=service.digest(pdf) or binding.get('legal_review')!='pending':
                    raise evidence.Invalid('Lawyer document differs from its pending source snapshot or PDF binding')
                expected={(e['edition_sha256'],e['pdf_page']) for e in snapshot['lawyer_review']['source_page_exhibits']}
                if {(e['source_sha256'],e['pdf_page']) for e in binding.get('exhibits',[])}!=expected: raise evidence.Invalid('Original-page exhibits are incomplete')
                for exhibit in binding['exhibits']:
                    name=exhibit['path']
                    if not name.startswith('source-page-images/') or ':' in name or '\\' in name or '..' in Path(name).parts: raise evidence.Invalid('Unsafe exhibit path')
                    data=(path.parent/name).read_bytes()
                    if service.digest(data)!=exhibit['sha256']: raise evidence.Invalid('Original-page exhibit bytes changed')
                    extra[name]=data
                extra['LAWYER_REVIEW.pdf']=pdf; extra['LAWYER_REVIEW.binding.json']=json.dumps(binding,indent=2).encode()
            result=review_pack.write_pack(snapshot,attachments,opts['output'],extra)
        except (ValueError,OSError,KeyError) as exc: raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result,indent=2))
