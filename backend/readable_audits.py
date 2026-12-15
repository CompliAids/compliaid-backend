"""Readable derivatives of approved snapshots; never an official compliance certificate."""
import io
from xml.sax.saxutils import escape
from django.http import HttpResponse
from django.db.models import Q
from . import models as m, reporting, signatures, delegation, service
from .views import api
from .evidence import Invalid, string

NOTICE='Customer audit record - not a regulator-issued compliance certificate. This PDF is not digitally signed, PKI accredited or trusted-timestamped. Verify the separate original archive and detached proofs. Legal applicability and professional approval remain separate.'


def lines(value,prefix='',depth=0):
    if depth>8: return [prefix+': [Nested detail: see the exact snapshot]']
    if isinstance(value,dict):
        result=[]
        for key,item in value.items(): result+=lines(item,(prefix+' / ' if prefix else '')+str(key).replace('_',' '),depth+1)
        return result
    if isinstance(value,list):
        result=[]
        for index,item in enumerate(value): result+=lines(item,prefix+f' [{index+1}]',depth+1)
        return result or [(prefix+': ' if prefix else '')+'None recorded']
    return [(prefix+': ' if prefix else '')+('unknown / not recorded' if value is None else str(value))]


def render(report,pack,proofs,kind='report'):
    from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer
    from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from pathlib import Path
    from django.conf import settings
    import reportlab
    configured=getattr(settings,'AUDIT_PDF_FONT_PATH','')
    path=Path(configured) if configured else Path('C:/Windows/Fonts/arial.ttf')
    if not path.is_file(): path=Path(reportlab.__file__).parent/'fonts'/'Vera.ttf'
    font_name='AuditUnicode-'+service.digest(str(path).encode())[:12]
    if font_name not in pdfmetrics.getRegisteredFontNames(): pdfmetrics.registerFont(TTFont(font_name,str(path)))
    styles=getSampleStyleSheet();styles.add(ParagraphStyle(name='BodySmall',fontName=font_name,fontSize=9,leading=13,spaceAfter=5,wordWrap='CJK'))
    for name in ('Title','Heading2'): styles[name].fontName=font_name
    styles['Title'].textColor=colors.HexColor('#133a2b');styles['Heading2'].textColor=colors.HexColor('#247956')
    out=io.BytesIO();story=[];count=0
    def text(value,style='BodySmall'):
        nonlocal count
        count+=len(str(value))
        if count>300000: raise Invalid('Readable output exceeds 300000 characters; select a smaller report')
        if any(ord(c)>32 and ord(c) not in pdfmetrics.getFont(font_name).face.charToGlyph for c in str(value)):
            raise Invalid('Readable output contains unsupported characters; configure an appropriate AUDIT_PDF_FONT_PATH')
        story.append(Paragraph(escape(str(value)).replace('\n','<br/>'),styles[style]))
    def section(title,value):
        text(title,'Heading2')
        for line in lines(value): text(line)
    text('CompliAid | '+('Audit review record' if kind=='report' else 'Attestation and proof-reference cover'),'Title')
    text(report.title,'Heading2');text(NOTICE)
    section('Exact approved scope',dict(workspace_id=str(report.workspace_id),report_id=str(report.pk),snapshot_sha256=report.snapshot_sha256,
        original_archive_sha256=pack.sha256,snapshot_at=report.snapshot.get('snapshot_at'),audit_cycle=report.snapshot.get('audit_cycle'),
        approval=reporting.serialise(report).get('status'),legal_applicability='Pending human legal/professional review'))
    section('Limitations and outstanding qualifications',report.snapshot.get('limitations',[]))
    if kind=='report':
        section('Recorded summary',report.snapshot.get('summary',{}))
        for run in report.snapshot.get('assessment_runs',[]): section('Saved assessment - '+str(run.get('id',run.get('run_id','recorded run'))),run)
        section('Requirements and separate decisions',report.snapshot.get('requirements',[]))
        section('Remediation actions',report.snapshot.get('remediation',[]))
        section('Plans',report.snapshot.get('plans',[]))
        section('Evidence version index',report.snapshot.get('evidence',[]))
        section('Regulatory source and clause references',report.snapshot.get('sources',[]))
        if report.snapshot.get('record_coverage'): section('Reviewed record annexes',report.snapshot['record_coverage'])
    section('Signatory statements and proof references',proofs or ['No cryptographic signature recorded. Independent release approval alone is not a digital signature.'])
    text('A typed name or the appearance of this cover does not establish accreditation, statutory certification, filing acceptance or an electronically signed PDF.','BodySmall')
    def footer(canvas,doc):
        canvas.saveState();canvas.setFont('Helvetica',7);canvas.setFillColor(colors.HexColor('#53615b'))
        canvas.drawString(40,27,'Customer audit record | Not an official compliance certificate');canvas.drawRightString(555,27,'Page '+str(doc.page));canvas.restoreState()
    SimpleDocTemplate(out,pagesize=(595.28,841.89),rightMargin=40,leftMargin=40,topMargin=40,bottomMargin=48,
        title='CompliAid customer audit record',author='CompliAid',pageCompression=1).build(story,onFirstPage=footer,onLaterPages=footer)
    return out.getvalue()


def proofs_for(report):
    grant=delegation.current();rows=report.signatures.select_related('key','actor','handoff__grant').order_by('created_at','pk');result=[]
    for row in rows:
        if grant and row.kind=='counter' and (not row.handoff_id or row.handoff.grant_id!=grant.pk): continue
        signatures.envelope(row)
        try: signatures.active_signature(row);revoked=False
        except service.Conflict: revoked=True
        result.append(dict(id=str(row.pk),kind=row.kind,signer=row.actor.get_full_name() or row.actor.email,
            signed_at=row.created_at.isoformat(),statement=row.payload.get('reason'),proof_sha256=row.sha256,key_fingerprint=row.key.fingerprint,
            status='revoked_or_inactive' if revoked else 'recorded_signature_verify_detached_proof',customer_reviewed_identity=row.payload.get('external_identity'),
            legal_effect='Not automatically a regulator certificate, trusted timestamp or verified accreditation'))
    return result


@api('GET')
def download(request,rid,kind='report'):
    report=reporting.report_for(request,rid,review_only=not delegation.current())
    if delegation.current(): delegation.permitted('reports.read','reports.download','signatures.read')
    pack,_=signatures.checked_pack(report)
    raw=render(report,pack,proofs_for(report),kind)
    reporting.audit(request,report,'readable_'+kind+'_downloaded')
    response=HttpResponse(raw,content_type='application/pdf');response['Content-Disposition']=f'attachment; filename="audit-{kind}-{report.pk}.pdf"'
    response['X-Content-SHA256']=service.digest(raw);response['Cache-Control']='private, no-store';return response


@api('GET')
def register(request):
    if delegation.current(): raise PermissionError('Customer audit register requires native reviewer authority')
    member=reporting.reviewer(request)
    from .audit_cycles import page
    limit,offset=page(request)
    rows=m.ComplianceReport.objects.filter(workspace=member.workspace,decision__outcome='approved').order_by('-created_at','pk')
    if request.GET.get('q'):
        query=string(request.GET['q'],'register query',200);rows=rows.filter(Q(title__icontains=query)|Q(snapshot_sha256__icontains=query))
    if request.GET.get('audit_cycle_id'):
        from .audit_cycles import cycle_for
        from .planning import uid
        cycle=cycle_for(request,uid(request.GET['audit_cycle_id']));rows=rows.filter(snapshot__audit_cycle__id=str(cycle.pk))
    return dict(count=rows.count(),records=[dict(reporting.serialise(r),proofs=proofs_for(r),cycle=r.snapshot.get('audit_cycle'),
        filing_receipts=list(m.AuditorFilingAssertion.objects.filter(deliverable__engagement__handoff__report=r).values('deliverable_id','status','sha256','actor_id','created_at')),
        legal_note=NOTICE) for r in rows[offset:offset+limit]])
