"""Render the optional reviewer brief with bundled ReportLab, outside runtime dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle

def render(snapshot_path,output):
    snapshot=json.loads(Path(snapshot_path).read_text(encoding='utf-8'))
    if snapshot.get('legal_review')!='pending': raise ValueError('Brief only supports a pending review snapshot')
    output=Path(output)
    if output.exists() or output.with_suffix('.binding.json').exists(): raise ValueError('Use new output paths; do not overwrite a reviewed brief')
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name='ReviewBody',fontName='Times-Roman',fontSize=12,leading=15,spaceAfter=8))
    styles.add(ParagraphStyle(name='ReviewTitle',fontName='Times-Bold',fontSize=19,leading=23,spaceAfter=14))
    styles.add(ParagraphStyle(name='ReviewHeading',fontName='Times-Bold',fontSize=15,leading=18,spaceBefore=10,spaceAfter=7,keepWithNext=True))
    styles.add(ParagraphStyle(name='ReviewSmall',fontName='Times-Roman',fontSize=10.5,leading=13,spaceAfter=6))
    story=[]
    def p(text,style='ReviewBody'): story.append(Paragraph(text,styles[style]))
    def literal(text,style='ReviewBody'): p(escape(str(text)).replace('\n','<br/>'),style)
    def heading(text): literal(text,'ReviewHeading')
    def page(title):
        if story: story.append(PageBreak())
        literal(title,'ReviewTitle')
    def table(headers,rows,widths):
        matrix=[[Paragraph(escape(str(x)),styles['ReviewSmall']) for x in headers]]
        matrix += [[Paragraph(escape(str(x)),styles['ReviewSmall']) for x in row] for row in rows]
        t=Table(matrix,colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eeeeee')),('GRID',(0,0),(-1,-1),.4,colors.HexColor('#d9d9d9')),
            ('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6)]))
        story.append(t); story.append(Spacer(1,8))
    n=len(snapshot['controls']); r=len(snapshot['requirements']); sources=snapshot['source_inventory']
    pdfs=sum(s['original_included'] for s in sources); passages=snapshot['passages']
    page('CompliAid source and control review')
    literal('Prepared '+snapshot['prepared_on']+' for a lawyer or DPCO')
    heading('Legal approval is pending')
    p('Please review the proposed legal mappings, actor and licence scope, interpretations, source editions, deadlines and evidence sufficiency. The backend has scoped engineering checks for all '+str(n)+' catalogue controls; that does not establish legal applicability or complete statutory coverage.')
    p('No reviewer, customer scope or professional approval has been supplied. The editable decision records remain blank or pending. Preparing or editing this handoff does not publish sources, approve an assessment, close tasks or set Met in Django.')
    heading('What is included')
    table(['Material','Purpose'],[
        ('29 control worksheets', 'Read the proposed mapping, actual executable boundary, evidence expectations, exact source locators and professional questions.'),
        (str(r)+' requirement records', 'Record separate decisions; do not carry one passing subtest into another requirement.'),
        (str(len(sources))+' source editions',str(pdfs)+' hash-checked original PDFs, retrieval metadata, indexed text and quality labels. Raw HTML/scripts are excluded.'),
        ('Fictional example and format checklist','Review an illustrative transfer-rule diagnostic and the existing audit-export format without customer data or invented sign-off.')],[150,318])
    p('Start with control-review-worksheets.md. Use source-review.csv, control-review.csv and requirement-review.csv for review decisions, or the structured review-decisions.json return form. Exact filenames, full SHA-256 hashes, retrieval dates and source URLs are in source-inventory.json. The complete package is covered by manifest.json.','ReviewSmall')

    page('Decisions and review procedure')
    table(['Record','What it establishes'],[
        ('Engineering evidence check','Whether selected cited facts support a bounded implementation method.'),
        ('Editorial source publication','Independent review of a frozen source package under the existing publication workflow.'),
        ('Professional legal review','A separately attributable opinion for the exact entity, licence/role, activity, territory and period. Pending in this pack.'),
        ('Human Met approval','Scoped evidence progress under the existing lifecycle. Separate from legal approval and certification.')],[145,323])
    for title,text in [
        ('1. Define scope','Confirm the engagement, reviewer qualification, entity, licence, processing role, activities, territory, period, conflicts and any independent check. General advice without a selected entity must stay general.'),
        ('2. Verify source authority','Check full operative editions, amendments and later directions. Record exact clause, source URL, retrieval date/hash, commencement, transitional and supersession basis. Archived retrieval is not a new currentness search.'),
        ('3. Review each requirement','Identify whether each cited rule is direct, supporting, voluntary, proposed or held. Record exclusions, thresholds, evidence sufficiency, trigger, deadline, exception and rationale separately.'),
        ('4. Return and action decisions','Return attributed advice and marked-up clauses securely. The project owner verifies the return and uses existing source-publication, plan applicability, assessment-review and audit workflows. There is no automatic review-file import or approval endpoint.')]:
        heading(title); p(text)
    literal('Global editorial publication records in this snapshot: '+str(len(snapshot['editorial_publications']))+'. Their integrity/history is listed separately; none is labelled legal approval.','ReviewSmall')

    for start,title in [(0,'Priority source and scope issues'),(5,'Further professional review issues')]:
        page(title)
        for issue in snapshot['held_issues'][start:start+5]:
            heading(issue['id']+' '+issue['title'])
            controls='All 29 controls' if len(issue['controls'])==29 else ', '.join(issue['controls'])
            literal(controls+'; source references: '+issue['source_ids'],'ReviewSmall')
            p(escape(issue['review_action']))
        p('All issues remain pending. Evidence of actual professional review is required before any held route is adopted. See held-issues.json and the per-control worksheets for the separate executable boundaries.','ReviewSmall')

    page('Source provenance and integrity')
    usable=sum(bool(p.get('mechanically_usable')) for p in passages)
    p('The source inventory contains '+str(len(sources))+' recorded editions and '+str(len(passages))+' indexed passage references. '+str(usable)+' passage references meet the native-text quality check; this is a mechanical readability check, not source approval or legal interpretation.')
    p(str(len(snapshot['integrity_issues']))+' mechanical source issues and '+str(len(snapshot['acquisition_issues']))+' historical acquisition errors are retained in review-pack.json. Original PDFs are included only after byte hashes match their recorded edition identifiers. Missing or unreviewed text is not promoted to approved text.')
    heading('Key source records to check')
    selected={pid.split('/')[0] for c in snapshot['controls'] for pid in c['source_roles'].values()}
    for code in ('P01','P02','B02','B04','S04','F01'):
        candidates=[s for s in sources if code in (s.get('source_ids') or '') and s['edition_sha256'] in selected]
        if not candidates: continue
        s=candidates[0]; retrieval=next((r for r in s['retrievals'] if r['source_url'].startswith('https://')),None)
        label=escape(code+' '+(s.get('title') or 'Archived source'))
        if retrieval: label='<link href='+quoteattr(retrieval['source_url'])+' color="black">'+label+'</link>'
        p(label,'ReviewSmall')
        literal('SHA-256 begins '+s['edition_sha256'][:16]+'; full identifier, filename and retrieval history are in source-inventory.json.','ReviewSmall')
    heading('Limits of the record')
    p('Hash verification detects byte changes. It is not a digital signature, proof of authorship, legal validity or proof that an instrument remains in force. Full licensed standards, missing operative routes and amendment/transcription decisions require professional review. Preparation date is not a legal effective date.')
    p('Raw HTML and embedded third-party scripts are not distributed. For HTML context sources the pack supplies indexed visible text and original retrieval metadata; the original HTML hash is not a hash of the extracted text.','ReviewSmall')

    page('Fictional evidence and audit feedback')
    p('The specimen uses the existing C05 transfer_basis rule and the saved fictional transfer packet. The normal typed extractor and fact validator feed the existing deterministic rule evaluator. No live assessment, human confirmation, source publication, upload/quarantine flow or approved report is created.')
    table(['Input variant','Technical result','Approval state'],[
        ('Complete fictional direct/onward mechanism records','Expected operation: evidenced','No human confirmation; legal review pending; Met not assessed.'),
        ('Same packet, onward basis omitted','Expected operation: unresolved','Missing basis remains open. No compliance or legal conclusion.')],[165,135,168])
    p('Inspect specimens/fictional-rule-walkthrough.json for the actual generated findings, evidence locators and fixed rule version. Its run_id and assessment sign-off are null. It is a format/evidence-method specimen, not a genuine audit pack.')
    heading('Feedback requested')
    for text in [
        'Do entity, actor, licence, application, environment, reporting period and exclusions make the scope clear?',
        'Are source editions, clause locators, quality labels and provenance sufficient to trace every proposed conclusion?',
        'Do complete populations, supporting evidence and operating observations justify the finding, and are contradictions visible?',
        'Are machine findings, independent human review, legal applicability and Met clearly distinct?',
        'What additional working papers, redactions, chain-of-custody records, professional wording or engagement-specific report sections are required?']:
        p(escape(text))
    p('AUDIT_PACK_FORMAT_REVIEW.md describes the existing audit-pack/1 exporter and its approval/download requirements. Please record actual professional format feedback there or with the returned review.','ReviewSmall')

    page('Return and acceptance checklist')
    p('Keep the issued pack and its manifest unchanged. Return a separately versioned review, marked-up clauses and any adopted professional opinion through an agreed secure channel. Record new hashes for the returned files; editing a return does not preserve the original manifest hashes.')
    table(['Complete for each decision','Record required'],[
        ('Reviewer and engagement','Name, professional role/credential, conflicts, exact scope and any independent reviewer.'),
        ('Source and interpretation','Authoritative edition/hash, clause, applicable actor/activity, operative period, amendments, rationale and conditions.'),
        ('Triggers and clocks','Event/awareness/request trigger, threshold, deadline, exception, extension and controlling source.'),
        ('Evidence sufficiency','Separate requirement decision, missing evidence, exclusions, conditions and professional reporting feedback.'),
        ('Attribution and follow-up','Opinion/reference, review date, independent check where required and next review date/basis.')],[145,323])
    heading('Item 9 remains open until actual review')
    p('The source gaps, applicability, interpretations, deadline decisions, pack feedback and professional release approval must be resolved or expressly conditioned by an identified qualified reviewer. An empty field, a checked engineering milestone, editorial publication or a passing test is not legal approval.')
    heading('Deferred work stays deferred')
    p('Provider selection and actual collectors, AI analyst quality work, combined manual testing and deployed release acceptance are outside this handoff. No emails, external grants, regulatory filings, customer data export or application-state transitions are performed.')
    literal('Reviewer: ____________________    Role/credential: ____________________','ReviewSmall')
    literal('Scope/opinion reference: ______________________________________________','ReviewSmall')
    literal('Review date: _________________    Independent check: __________________','ReviewSmall')

    def footer(canvas,doc):
        canvas.saveState(); canvas.setFont('Times-Roman',9)
        canvas.drawString(72,34,'CompliAid professional review handoff: legal approval pending')
        canvas.drawRightString(540,34,str(doc.page)); canvas.restoreState()
    output.parent.mkdir(parents=True,exist_ok=True)
    SimpleDocTemplate(str(output),pagesize=letter,rightMargin=72,leftMargin=72,topMargin=60,bottomMargin=56,
        title='CompliAid source and control review',author='CompliAid',subject='Pending professional review').build(story,onFirstPage=footer,onLaterPages=footer)
    binding=dict(snapshot_sha256=hashlib.sha256(json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
        pdf_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),legal_review='pending',renderer='reportlab',prepared_on=snapshot['prepared_on'])
    output.with_suffix('.binding.json').write_text(json.dumps(binding,indent=2),encoding='utf-8')
    print(json.dumps(dict(pdf=str(output),**binding)))

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('snapshot'); parser.add_argument('--output',required=True)
    args=parser.parse_args(); render(args.snapshot,args.output)
