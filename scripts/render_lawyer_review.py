"""Render the substantive legal-review proposals. Uses optional bundled document tooling."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape,quoteattr
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,PageBreak,Image,KeepTogether

def digest(data): return hashlib.sha256(data).hexdigest()
def render(snapshot_path,output,source_root,poppler):
    snapshot=json.loads(Path(snapshot_path).read_text(encoding='utf-8')); material=snapshot['lawyer_review']
    if snapshot['legal_review']!='pending' or material['legal_review']!='pending': raise ValueError('Only pending review material is supported')
    output=Path(output); source_root=Path(source_root)
    if output.exists() or output.with_suffix('.binding.json').exists(): raise ValueError('Use a new versioned output path')
    styles={
        'title':ParagraphStyle('title',fontName='Times-Bold',fontSize=17,leading=20,spaceAfter=9),
        'heading':ParagraphStyle('heading',fontName='Times-Bold',fontSize=11.7,leading=14,spaceBefore=7,spaceAfter=3,keepWithNext=True),
        'body':ParagraphStyle('body',fontName='Times-Roman',fontSize=11.2,leading=13.4,spaceAfter=5),
        'quote':ParagraphStyle('quote',fontName='Times-Roman',fontSize=10.3,leading=12.3,leftIndent=12,rightIndent=8,spaceAfter=4),
        'meta':ParagraphStyle('meta',fontName='Times-Roman',fontSize=8.5,leading=10.2,spaceAfter=3),
        'source':ParagraphStyle('source',fontName='Times-Bold',fontSize=9.5,leading=11.3,spaceBefore=3,spaceAfter=3,keepWithNext=True),
        'hash':ParagraphStyle('hash',fontName='Courier',fontSize=7.7,leading=9.5,spaceAfter=3)}
    def clean(text): return str(text).replace('\ufffd','[?]')
    def P(text,style='body',markup=False):
        return Paragraph(text if markup else escape(clean(text)),styles[style])
    story=[]
    def add(text,style='body'): story.append(P(text,style))
    add('CompliAid: document for legal review','title')
    add('Prepared '+material['prepared_on']+' | Legal approval pending','meta')
    add('What the lawyer is being asked to review','heading')
    add('The following 29 control records contain archived source wording, the checks implemented in the backend, a proposed applicability/reading, and specific questions. Please confirm, qualify or reject the proposed mappings for an identified client and period. No legal interpretation has been adopted.')
    add('Required client facts','heading')
    add('Legal entity: not supplied. Licence/processing role: not supplied. Activities, territories and assessment period: not supplied. A general mapping opinion must not be represented as a scoped approval for a particular company.')
    add('How to read the source extracts','heading')
    add('Quoted indexed text is partial and line breaks are collapsed. Any unresolved extraction glyph is displayed as [?]; the exact extracted characters remain in LAWYER_REVIEW.json. Read the full original clause, adjacent provisions, exceptions and amendments before deciding.')
    add('The B06, SEC Rule 76 and Cybercrimes passages include draft visual transcriptions. Annexes A-C reproduce the original page images for comparison. The candidates have not changed the source index or activated a held backend route. Publisher listings for standards are labelled context only, not normative clauses.')
    add('Questions that need explicit decisions','heading')
    for text in [
        'Bank/PSB duties versus PSP, other financial institution, SEC, lending and processing-role duties.',
        'The separate B02 annual self-assessment route versus B04 and SEC dated exercises, including triggers, data periods and deadlines.',
        'Whether the engineering evidence and selected populations are enough to support each actual duty, rather than merely a narrower method.',
        'Source authority/currentness, partial amendments, licensing/contractual standards and the held statutory retention route.']:
        add(text)
    add('Inventory correction and record','heading')
    add('This version has 29 controls and 55 requirement records. It corrects the earlier handoff that flattened C02 into one row: processing_records, retention_schedule and retention_disposal are separate. The original issued pack is preserved.')
    add('All decisions remain pending. Provider selection, AI analyst work and combined manual testing are deferred.','meta')

    for c in material['controls']:
        story.append(PageBreak()); add(c['control']+' '+c['title'],'title')
        add('Legal approval: pending | Rule '+c['rule_version']+' | Reviewer/confirmed client scope: not supplied','meta')
        add('Separate requirements: '+', '.join(k or '(whole control; omit API requirement_key)' for k in c['requirement_keys']),'meta')
        add('Source clauses for review','heading')
        for q in c['source_clauses']:
            label=q['source_id']+' | '+q['clause']+' | '+('PDF page '+str(q['pdf_page']) if q['pdf_page'] else 'web context')
            source=q['source_record']; url=next((r['source_url'] for r in source['retrievals'] if r['source_url'].startswith('https://')),None)
            parts=[P(label,'source'),P(q['excerpt']+(' [excerpt]' if q.get('excerpt_is_partial') else ''),'quote')]
            suffix='Draft visual transcription; verify against Annex '+q['annex']+'. Held status unchanged.' if q['extraction_method'].startswith('visual') else 'Indexed '+q['source_quality']+'; partial extract, not a full statement of the duty.'
            if 'Publisher' in q['clause'] or 'publisher' in q['clause']: suffix='Publisher context only: full normative criteria not supplied.'
            if url: parts.append(P('<link href='+quoteattr(url)+' color="black">Publisher URL</link> | '+escape(suffix),'meta',True))
            else: parts.append(P(suffix,'meta'))
            parts.append(P('SHA-256 '+q['edition_sha256'],'hash'))
            story.append(KeepTogether(parts))
        for heading,key in [('Proposed applicability','proposed_applicability'),('Proposed reading for review','proposed_reading'),('What the backend checks','backend_checks')]:
            add(heading,'heading'); add(c[key])
        add('Specific questions for the lawyer','heading')
        for n,question in enumerate(c['specific_questions'],1): add(str(n)+'. '+question)
        add('Decision pending: confirm / qualify / reject / unresolved. Record the exact scope, clause, conditions, rationale, operative period, reviewer and date in the return sheets.','meta')

    story.append(PageBreak()); add('Requested professional response','title')
    add('No approval is pre-filled','heading')
    add('Complete source-review.csv, control-review.csv and requirement-review.csv, or review-decisions.json. Use the 55 separate requirement records. For each proposed mapping identify the exact client/licence/processing role, service, territory and period before making a scoped applicability decision.')
    for title,body in [
        ('Source decision','Record the authoritative instrument and edition/hash, exact clause, authority, commencement/transition, currentness check, amendments and the particular clauses replaced. A new circular need not replace every part of an earlier document.'),
        ('Interpretation and scope','State what the duty requires, to whom it applies, exclusions/exceptions, any incorporated contractual or licensed-standard requirements, and whether the proposed evidence method is sufficient or needs changes.'),
        ('Triggers and clocks','Confirm event/awareness/request triggers, coverage periods, thresholds, calculation basis, extensions and recipient routes. Distinguish an actual legal deadline from a customer-selected test objective or review cycle.'),
        ('Evidence and reporting','Identify any additional population, workpapers, operating evidence, independence, authenticity, redaction, chain-of-custody or reporting language needed. A source hash is not a signature or certification.'),
        ('Attribution and adoption','Supply the reviewer/qualification, engagement/opinion reference, date, conditions and independent check where appropriate. Return marked-up provisions and adopted advice securely; retain this issued pack unchanged.')]:
        add(title,'heading'); add(body)
    add('The project owner will verify and action advice through the existing supported editorial publication, applicability, review and reporting workflows. Completing or signing a sheet does not automatically alter Django source status, assessments, task closure, Met or legal-review fields.')
    add('Name / professional role: ________________________________________________')
    add('Engagement, client scope and opinion reference: ______________________________')
    add('Review date / independent check: __________________________________________')

    exhibits=[]; image_dir=output.parent/'source-page-images'; image_dir.mkdir(parents=True,exist_ok=True)
    for e in material['source_page_exhibits']:
        original=source_root/(e['edition_sha256']+'.pdf')
        if digest(original.read_bytes())!=e['edition_sha256']: raise ValueError('Original-page exhibit source digest differs')
        path=image_dir/e['image_name']
        if path.exists(): raise ValueError('Do not overwrite an existing original-page exhibit')
        subprocess.run([poppler,'-f',str(e['pdf_page']),'-l',str(e['pdf_page']),'-singlefile','-r','140','-png',str(original),str(path.with_suffix(''))],check=True,capture_output=True)
        from PIL import Image as PILImage
        with PILImage.open(path) as im: width,height=im.size
        scale=min(500/width,625/height)
        story.append(PageBreak()); add('Annex '+e['annex']+': '+e['source_id']+' original page '+str(e['pdf_page']),'title')
        add('Original page image for comparison. Draft transcriptions remain unreviewed; this exhibit does not activate any legal or backend mapping.','meta')
        add('SHA-256 '+e['edition_sha256'],'hash')
        story.append(Image(str(path),width=width*scale,height=height*scale))
        exhibits.append(dict(path='source-page-images/'+path.name,sha256=digest(path.read_bytes()),source_sha256=e['edition_sha256'],pdf_page=e['pdf_page']))
    def footer(canvas,doc):
        canvas.saveState(); canvas.setFont('Times-Roman',8.5)
        canvas.drawString(48,25,'CompliAid substantive legal review | All professional decisions pending')
        canvas.drawRightString(564,25,str(doc.page)); canvas.restoreState()
    output.parent.mkdir(parents=True,exist_ok=True)
    SimpleDocTemplate(str(output),pagesize=letter,leftMargin=48,rightMargin=48,topMargin=43,bottomMargin=43,
        title='CompliAid substantive lawyer review: 29 controls',author='CompliAid',subject='Source clauses, engineering checks and proposed legal mappings; pending').build(story,onFirstPage=footer,onLaterPages=footer)
    binding=dict(snapshot_sha256=digest(json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),
        pdf_sha256=digest(output.read_bytes()),legal_review='pending',document_type='substantive_lawyer_review',exhibits=exhibits)
    output.with_suffix('.binding.json').write_text(json.dumps(binding,indent=2),encoding='utf-8')
    print(json.dumps(dict(pdf=str(output),**binding)))

if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('snapshot'); parser.add_argument('--output',required=True)
    parser.add_argument('--source-root',required=True); parser.add_argument('--poppler',required=True)
    a=parser.parse_args(); render(a.snapshot,a.output,a.source_root,a.poppler)
