"""Read-only regulatory handoff. Preparing a pack never publishes or approves sources."""
import hashlib
import io
import json
import re
import csv
import zipfile
from pathlib import Path
from . import models, library, service, control_registry as registry, privacy_sources, catalogue_contracts, rules
from .evidence import Invalid, iso_day

SCHEMA='source-control-review/1'
EXCLUDED_SHA='bce35d1147717bd2bcdfcf3b0d3ad52399e87de1c29e3d87bb9a2faab20ce4cc'
REVIEW_FIELDS=dict(status='pending',reviewer=None,professional_role=None,credential_reference=None,
    entity=None,licence_class=None,processing_role=None,activity=None,territory=None,period_start=None,period_end=None,
    authoritative_source=None,clause=None,decision=None,rationale=None,conditions=None,effective_from=None,effective_until=None,
    supersession_basis=None,deadline_basis=None,reviewed_at=None,independent_reviewer=None,next_review_on=None)
SOURCE_REVIEW_FIELDS=dict(status='pending',reviewer=None,professional_role=None,credential_reference=None,
    authority_confirmation=None,operative_edition=None,verified_primary_url=None,currentness_checked_on=None,
    transcription_accuracy=None,transcription_reference=None,amends_edition=None,amendment_scope=None,
    replaced_clauses=None,effective_from=None,effective_until=None,transition_basis=None,
    supersession_basis=None,decision=None,rationale=None,conditions=None,reviewed_at=None,independent_reviewer=None)
HELD_PASSAGES={
    'ab524e0bb2908376986f54c5197180e0ee87edf6343d890dd4e7b6ad09fc2f36':(1,2,4),
    'de971991ce71e4c146d9ca33176445ecc0dcfd00429d8954df8cd31e97ba62b4':(9,),
    'f7b1a8cf2da126fd47bf8798f5e2ae836fb0dca5487a35f7ae9f06f880a919ec':(4,)}
QUESTIONS={
 'C01':'Confirm entity, services, territory and regulator. Which permission instrument covers each activity? B06 OCR is held; does the SEC/NDPC slice cover the intended entity?',
 'C02':'Confirm processing roles, completeness of the register and purpose-specific retention bases, triggers and copies. Is the open-banking branch needed? No universal retention period is inferred.',
 'C03':'Which likely-high-risk triggers apply, when is a DPIA required, and what residual-risk or consultation decisions must precede processing? Distinguish controller and processor roles.',
 'C04':'Confirm processor/subprocessor roles and executed contract terms separately from performed reviews. Does any bank third-party route also apply?',
 'C05':'Confirm each direct and onward destination/recipient/purpose and the adequacy, safeguard or exception basis. Does the actual pilot have international transfers?',
 'C06':'Confirm major-importance designation, tier, exemptions, entity, registration route, commencement/renewal and material-change requirements. Reconcile GAID Schedule 7 and the standalone notice.',
 'C07':'Confirm the applicable audit period, tier, establishment date, current directions, audit completion and filing/renewal route. Review OHL treatment and CAR fees separately from registration fees.',
 'C08':'Which licence classes are bound by the 2024 bank/PSB access-review provision? Confirm periodicity, least-privilege interpretation, complete population and what establishes effective removal.',
 'C09':'Confirm the bank/PSB scope and which access paths require strong authentication/layering. Assess exceptions and distinguish configuration from observed enforcement.',
 'C10':'Confirm processing role and section 39 security expectations. Does the supporting security evidence method suffice for this scope? The SEC branch is not implemented by this slice.',
 'C11':'Confirm readiness, exercise and real-incident duties separately, including role, trigger, awareness, recipient, immediate/72-hour or other applicable clocks, phased information and delay justification.',
 'C12':'Confirm recovery expectations for personal-data processing and evidence of actual recovery. Separately decide the CBN bank/PSB route, which is not activated by this supporting NDPA slice.',
 'C13':'Confirm bank/PSB licence, critical dependency and outsourcing scope. Are assurance rights, performed supplier review, joint exercise objectives and follow-up sufficient?',
 'C14':'Confirm bank/PSB applicability, distinct assurance activity/cadence requirements and assessor independence. Which source requires each clock? An unsuccessful collection is not a clean scan.',
 'C15':'Confirm the covered released version, pre-release risk assessment and timely sign-off. The SEC sub-broker branch is not implemented by this B02 slice.',
 'C16':'Confirm the specific CBN or SEC request, addressee, questionnaire, reporting period, deadline/extension, signatory and receipt. The November 2026 SEC exercise is not an annual clock.',
 'C17':'Confirm covered privileged events, log scope, review cadence and retention basis. Do supplied logs demonstrate collection only, or an attributable review and issue resolution?',
 'C18':'Confirm open-banking participant role and licence, applicable data-path classification, handling and endpoint-protection requirements, exceptions and complete field/endpoint populations.',
 'C19':'Confirm robo-adviser role, operative S03 requirements, pre-launch versioned tests and independent qualified monitoring. The S02 Rule 76 route awaits reviewed transcription.',
 'C20':'Confirm whether supporting NDPA/voluntary capacity, assurance and communications-backup methods apply. Direct SEC Rule 76(g-j) remains held; do not equate publisher context with a licensed standard.',
 'C21':'Confirm DAOP role, operative S04 edition/approval and platform-specific monitoring/mitigation duties. S05 proposals are not operative rules and custody-only actors use a separate route.',
 'C22':'Confirm F01 authenticity/operative version, BOFIA boundary and covered lender/service-provider role. Distinguish usage statements from privacy requests and confirm the applicable deadline.',
 'C23':'Confirm operative ATM/POS subclauses, actor/responsibility split and later circulars. Acquirer, PTSP, terminal owner and merchant duties differ. Web/mobile branches remain outside this contract.',
 'C24':'Confirm scheme-board duties, new versus existing product review and action requirements. Does the entity actually have board responsibilities, and what review schedule is justified?',
 'C25':'Confirm actual card-data/security-impacting scope, exclusions, segmentation and validation obligations using authorised full PCI materials. Tokenisation is not automatic exclusion; B10 incorporation remains held.',
 'C26':'Confirm risk-management scope, section 39 implementation method, treatment/acceptance authority and residual-risk review. Licensed ISO/NIST mappings are not provided by this NDPA slice.',
 'C27':'Confirm the voluntary/contractual engagement, criteria, components, period, report kind, assessor and exclusions. Publisher pages do not establish licensed ISO/SOC clauses or certification.',
 'C28':'Confirm privacy retention, covered statutory provider/data class, preservation authority, release scope and custody integrity. Read the Cybercrimes amendment before imposing any provider-specific duration.',
 'C29':'Confirm approved custodian role, operative Part C edition and client-data/supplier safeguards, separately from DAOP duties. Do not collect signing keys or seed phrases.'}

HELD=[
 ('H01',['C01'],'B06','Unreviewed payment-category OCR','Check the original page images and record an attributable reviewed transcription; resolve licence/category scope.'),
 ('H02',['C15','C19','C20'],'S02','Rule 76 text incomplete or outside the executable slice','Check page 9 against original images and confirm full subclauses, operative edition and role. Do not approve a page-number-only extract.'),
 ('H03',['C28'],'L02','Cybercrimes amendment OCR unreviewed','Review L01 section 38 together with the actual amendment and covered actor/data before prescribing any duration.'),
 ('H04',['C21','C29'],'S04','Operative SEC edition and role unresolved','Confirm DAOP versus custodian approval, operative edition and subsequent directions. S05 remains a proposal.'),
 ('H05',['C22'],'F01','Gazette authenticity and BOFIA boundary unresolved','Verify operative instrument, placeholders, covered role and request/deadline interpretation.'),
 ('H06',['C25','C26','C27'],'T01 T02 T03 T04 T06','Licensed standards and assurance criteria not supplied in full','Use lawfully obtained full materials where needed; identify contractual/supervisory incorporation, criteria, scope and qualified assessor.'),
 ('H07',['C02','C04','C10','C11','C12','C15','C20','C23','C26'],'B02 B07 B09 S02','Research routes exceed the documented executable slices','Assess each additional CBN/SEC/other-law or channel route separately. Do not treat a supporting method as implementation of every research citation.'),
 ('H08',list(QUESTIONS),'all','Currentness, amendments, effective dates and legal applicability pending','Confirm the law in force for each assessed period, later circulars/partial amendments and scoped actor/activity applicability. The off-site localisation FAQ is unverified and excluded. This pack does not perform a new legal-currentness search.'),
 ('H09',['C05','C06','C07','C11','C16','C22'],'P01 P02 P03 B04 S06 F01','Triggers, tiers, routes and clocks require human decisions','Review transfer mechanisms, registration/audit tiers and fees, awareness/request clocks, exceptions and reporting periods separately.'),
 ('H10',list(QUESTIONS),'all','Professional audit-pack feedback and release approval outstanding','Assess sufficiency of evidence, conclusions, citations, redaction, exclusions, independence and permitted professional claims. Record actual release approval separately.')]

def catalogue():
    result={}
    for line in (library.ROOT/'03-controls.md').read_text(encoding='utf-8-sig').splitlines():
        if not re.match(r'^\| C\d{2} ',line): continue
        name,mapping,owner,procedure=[s.strip() for s in line.strip('|').split('|')]
        code,title=name.split(' ',1)
        result[code]=dict(control=code,title=title,research_mapping=mapping,owner_evidence=owner,proposed_test=procedure)
    if set(result)!=set(registry.SUPPORTED) or len(result)!=29:
        raise Invalid('Catalogue and executable registry must contain exactly the same 29 controls')
    return result

def source_roles(code):
    if code in privacy_sources.SOURCES: return privacy_sources.SOURCES[code]
    return {**{loc:library.B02+'/'+loc for loc in registry.PROVISIONS[code]},'scope':library.B02+'/page:5'}

def keys(code):
    if code=='C02':
        from .processing_register import REQUIREMENTS
        return sorted(REQUIREMENTS)
    value=getattr(registry.MODULES.get(code),'REQUIREMENTS',None)
    if isinstance(value,dict): value=value.get(code)
    return sorted(value) if value else [None]

def binding(code):
    if code in {'C02','C03','C04'}: return 'Approved processing-register input and observed time'
    if code=='C11': return 'Approved breach-response-plan input and observed time'
    return 'Direct cited evidence; no register/response-plan binding'

def collect(as_of):
    """Read global research/library rows only. Never query customer workspaces."""
    iso_day(as_of)
    raw=json.loads((library.ROOT/'library/sources.json').read_text(encoding='utf-8-sig'))
    controls=catalogue(); requirements=[]; passage_ids=set()
    for code,row in controls.items():
        roles=source_roles(code); passage_ids.update(roles.values())
        row.update(rule_version=rules.version(code),requirement_keys=keys(code),source_roles=roles,
            legal_applicability='pending',source_currentness='pending_professional_review',
            implementation_boundary=registry.applicability(code),binding=binding(code),
            professional_questions=QUESTIONS[code],held_issue_ids=[h[0] for h in HELD if code in h[1]],
            review=dict(REVIEW_FIELDS))
        for key in row['requirement_keys']:
            if code in catalogue_contracts.REQUIREMENTS:
                from .catalogue_rules import requirement_sources
                candidates=sorted(requirement_sources(code,key))
            else: candidates=[roles[key]] if key in roles else sorted(set(roles.values()))
            requirements.append(dict(control=code,requirement_key=key,api_omits_requirement_key=key is None,
                source_candidates=candidates,applicability_question=QUESTIONS[code],review=dict(REVIEW_FIELDS)))
    active_passages=set(passage_ids)
    passage_ids.update(sha+'/page:'+str(p) for sha,pages in HELD_PASSAGES.items() for p in pages)
    passages=[]; editions={}; issues=[]
    for pid in sorted(passage_ids):
        p=models.Passage.objects.select_related('edition').filter(pk=pid).first()
        if not p:
            passages.append(dict(id=pid,quality='missing',text=None,source_review='pending',mapping_use='active_candidate' if pid in active_passages else 'held_transcription_candidate'))
            issues.append(dict(kind='missing_indexed_passage',passage_id=pid))
            continue
        editions[p.edition_id]=p.edition
        usable=p.quality=='extracted' and len(''.join(c for c in p.text if c.isalpha()))>=30
        passages.append(dict(id=pid,edition_sha256=p.edition_id,locator=p.locator,pdf_page=p.page,
            quality=p.quality,text=p.text,text_sha256=service.digest(p.text.encode()),
            mapping_use='active_candidate' if pid in active_passages else 'held_transcription_candidate',
            mechanically_usable=usable,source_review='pending',legal_review='pending'))
        if not usable: issues.append(dict(kind='passage_needs_review',passage_id=pid,quality=p.quality))
    # Include provenance for held instruments even though no executable route uses them.
    held_ids={'B06','S02','L01','L02','S05','B10','F01','T02','T04'}
    selected={pid.split('/')[0] for pid in passage_ids}
    referenced_ids=held_ids|set(re.findall(r'\b[A-Z]\d{2}\b',' '.join(c['research_mapping'] for c in controls.values())))
    for meta in raw.values():
        if set(re.findall(r'[A-Z]\d{2}',meta.get('ids','')))&referenced_ids and meta.get('sha256'): selected.add(meta['sha256'])
    source_rows=[]; attachments={}
    for sha in sorted(selected):
        retrievals=[dict(source_url=url,retrieval_date=m.get('retrieved_utc'),resolved_url=m.get('resolved_url'),
            filename=m.get('file'),reported_sha256=m.get('sha256'),acquisition_error=m.get('error'))
            for url,m in raw.items() if m.get('sha256')==sha]
        edition=editions.get(sha) or models.Edition.objects.filter(pk=sha).first()
        # A manifest-only held source may not yet be indexed. Preserve original bytes
        # only after matching the recorded digest; never promote OCR or source status.
        archived=None; filename=next((r['filename'] for r in retrievals if r['filename']),None)
        if edition: archived=bytes(edition.original)
        elif filename:
            path=(library.ROOT/'library'/filename).resolve()
            if path.is_relative_to((library.ROOT/'library').resolve()) and path.is_file(): archived=path.read_bytes()
        if archived is not None and service.digest(archived)!=sha: raise Invalid('Source byte-integrity failure: '+sha)
        unverified=bool(edition and edition.quality=='unverified') or bool(filename and 'faq' in filename.lower())
        included=bool(archived and filename and filename.lower().endswith('.pdf') and sha!=EXCLUDED_SHA and not unverified)
        if included: attachments['sources/'+sha+'.pdf']=archived
        source_rows.append(dict(edition_sha256=sha,source_ids=edition.ids if edition else next((m.get('ids') for m in raw.values() if m.get('sha256')==sha),None),
            title=edition.title if edition else next((m.get('title') for m in raw.values() if m.get('sha256')==sha),None),
            filename=filename,integrity_checked_on=as_of,bytes_match_recorded_hash=archived is not None,
            indexed_edition_quality=edition.quality if edition else 'not_indexed',original_included=included,
            review_use='active_source_candidate' if any(pid.startswith(sha+'/') for pid in active_passages) else 'held_or_research_context',
            authority_status='unverified_candidate_do_not_rely' if unverified else 'pending_professional_verification',
            inclusion_note='Original PDF bytes' if included else 'Unverified source body excluded; metadata only' if unverified else 'Metadata and indexed passage text only; raw HTML/embedded scripts are not distributed',
            legal_currentness='pending',retrievals=retrievals))
        if not archived: issues.append(dict(kind='original_unavailable',edition_sha256=sha))
    publications=[]
    for p in models.LibraryPublication.objects.order_by('created_at'):
        actions=list(p.events.order_by('id').values('action','created_at'))
        states={a['action'] for a in actions}
        publications.append(dict(id=str(p.pk),sha256=p.sha256,controls=p.payload.get('controls'),
            effective_from=p.payload.get('effective_from'),effective_until=p.payload.get('effective_until'),
            state='withdrawn' if 'withdrawn' in states else 'published' if 'published' in states else 'returned' if 'returned' in states else 'draft',
            record_integrity=service.digest(service.canonical(p.payload).encode())==p.sha256,
            history=[dict(action=a['action'],created_at=a['created_at'].isoformat()) for a in actions],
            legal_review='pending',notice='Editorial publication is not legal approval; no customer or reviewer personal data exported'))
    held=[dict(id=i,controls=c,source_ids=s,title=t,review_action=a,status='pending',owner=None,decision=None,reviewed_at=None) for i,c,s,t,a in HELD]
    return dict(schema=SCHEMA,prepared_on=as_of,legal_review='pending',purpose='Lawyer/DPCO review of engineering mappings; not an approval or compliance certificate',
        currentness_notice='Archived retrievals only; no new legal-currentness search or supersession conclusion.',
        customer_data_included=False,controls=list(controls.values()),requirements=requirements,source_inventory=source_rows,
        passages=passages,editorial_publications=publications,held_issues=held,integrity_issues=issues,
        acquisition_issues=[dict(source_url=url,source_ids=m.get('ids'),retrieval_date=m.get('retrieved_utc'),issue=m['error']) for url,m in raw.items() if m.get('error')],
        deferred=['provider selection and actual collectors','AI analyst quality work','combined manual testing','deployed acceptance']),attachments

def csv_bytes(fields,rows):
    stream=io.StringIO(newline=''); writer=csv.DictWriter(stream,fieldnames=fields); writer.writeheader()
    for row in rows:
        values={k:row.get(k) for k in fields}
        for k,v in values.items():
            if isinstance(v,(list,dict)): v=json.dumps(v,ensure_ascii=False)
            if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')): v="'"+v
            values[k]=v
        writer.writerow(values)
    return stream.getvalue().encode('utf-8-sig')

def markdown(snapshot):
    lines=['# Control review worksheets','', 'Prepared '+snapshot['prepared_on']+'. Every legal decision is pending. Research mappings are proposals; the executable slice is narrower where stated.',
        '', 'Complete the editable CSV/JSON decision records separately for each requirement. Source IDs/locators resolve in passages.json and source-inventory.json. Do not equate editorial publication, technical evidence or Met with legal approval.','']
    for c in snapshot['controls']:
        lines += ['## '+c['control']+' '+c['title'],'','**Research mapping (proposed):** '+c['research_mapping'],'',
            '**Executable boundary:** '+c['implementation_boundary'],'','**Requirement keys:** '+', '.join(k or '(whole control; omit API requirement_key)' for k in c['requirement_keys']),'',
            '**Input binding:** '+c['binding'],'','**Evidence requested:** '+c['owner_evidence'],'','**Proposed evidence test:** '+c['proposed_test'],'',
            '**Professional questions:** '+c['professional_questions'],'','**Source roles and exact indexed locators:**','']
        lines += ['- '+role+': `'+pid+'`' for role,pid in c['source_roles'].items()]
        lines += ['', '**Issues:** '+', '.join(c['held_issue_ids']), '',
            '**Review record:** Pending. Reviewer / qualification / exact entity, licence, role, activity, territory, period / authoritative clause / interpretation / effective and supersession basis / triggers and clocks / conditions / rationale / independent check / review date: **to be completed**.','']
    return '\n'.join(lines).encode()

def write_pack(snapshot,attachments,directory,extra=None):
    directory=Path(directory)
    if directory.exists() and any(directory.iterdir()): raise Invalid('Use an empty output directory; never overwrite a returned review')
    output=directory.parent/(directory.name+'.zip')
    if output.exists(): raise Invalid('ZIP already exists; use a new versioned output name')
    files=dict(attachments)
    dump=lambda value:json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True).encode()
    files['review-pack.json']=dump(snapshot)
    files['control-review-worksheets.md']=markdown(snapshot)
    files['control-review.csv']=csv_bytes(['control','title','research_mapping','implementation_boundary','professional_questions',*REVIEW_FIELDS],
        [{**r,**r['review']} for r in snapshot['controls']])
    files['requirement-review.csv']=csv_bytes(['control','requirement_key','api_omits_requirement_key','source_candidates','applicability_question',*REVIEW_FIELDS],
        [{**r,**r['review']} for r in snapshot['requirements']])
    files['source-inventory.json']=dump(snapshot['source_inventory'])
    files['source-review.csv']=csv_bytes(['edition_sha256','source_ids','title','filename','retrievals','authority_status','indexed_edition_quality',*SOURCE_REVIEW_FIELDS],
        [{**r,**SOURCE_REVIEW_FIELDS} for r in snapshot['source_inventory']])
    files['passages.json']=dump(snapshot['passages'])
    files['held-issues.json']=dump(snapshot['held_issues'])
    files['editorial-publications.json']=dump(snapshot['editorial_publications'])
    files['review-decisions.json']=dump(dict(schema='professional-review-return/1',pack_schema=SCHEMA,legal_review='pending',
        notice='Blank return form only. Editing this file cannot approve or activate anything in Django.',reviewer=None,
        scope=None,source_reviews=[dict(edition_sha256=r['edition_sha256'],review=dict(SOURCE_REVIEW_FIELDS)) for r in snapshot['source_inventory']],
        control_reviews=[dict(control=r['control'],review=dict(REVIEW_FIELDS)) for r in snapshot['controls']],
        requirement_reviews=[dict(control=r['control'],requirement_key=r['requirement_key'],review=dict(REVIEW_FIELDS)) for r in snapshot['requirements']]))
    files['README.md']=('''# Source and control review pack

Legal review: PENDING. No customer data. Preparation is not legal approval, publication or a compliance certificate.

Start with control-review-worksheets.md and the editable source-review.csv / control-review.csv / requirement-review.csv. Source filenames, SHA-256, retrieval dates and URLs are in source-inventory.json. Exact indexed text and quality labels are in passages.json, including expressly held transcription candidates. Original PDFs use their recorded hash as filename under sources/. Raw HTML, unverified FAQ bodies, embedded scripts and private workspace records are excluded.

Return completed review sheets and supporting marked-up clauses to the project owner through an agreed secure channel. Identify the exact entity, licence/processing role, activity, territory and assessed period. Record any partial amendments, supersession, effective dates, exceptions, thresholds and deadlines. Pending/not-applicable/conditional conclusions require reasons. Never infer legal approval from an empty cell, a successful technical test or an editorial publication.

Existing routes for subsequently actioning verified decisions are described in WORKFLOW.md. This pack has no import/approval endpoint; editing a file has no application side effect. Keep source corrections, editorial review, applicability decisions and actual professional release approval separate and attributable. Retain the original pack manifest with the returned review; any edited return has different hashes and is not the original issued pack.

manifest.json hashes every payload file except itself. SHA-256 detects byte changes; it is not a signature or proof of legal validity. The issuer separately records the ZIP SHA-256. Verify the manifest before using the pack.
''').encode()
    files.update(extra or {})
    for name in files:
        if Path(name).is_absolute() or '..' in Path(name).parts or '\\' in name or ':' in name: raise Invalid('Unsafe pack path')
    manifest=dict(schema=SCHEMA,prepared_on=snapshot['prepared_on'],legal_review='pending',
        files=[dict(path=p,sha256=service.digest(data),size=len(data)) for p,data in sorted(files.items())],
        notice='No digital signature, legal approval or application-state transition')
    files['manifest.json']=dump(manifest)
    directory.mkdir(parents=True,exist_ok=True)
    for name,data in files.items():
        path=directory/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16; archive.writestr(info,data)
    return dict(directory=str(directory),zip=str(output),zip_sha256=service.digest(output.read_bytes()),files=len(files),
        controls=len(snapshot['controls']),requirements=len(snapshot['requirements']),legal_review='pending')
