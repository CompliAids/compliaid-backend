"""Final catalogue batch: typed, cited evidence contracts with separate human decisions."""
from datetime import timedelta
import hashlib
import json
import re
from . import catalogue_contracts as contracts, continuity_rules
from .catalogue_contracts import REQUIREMENTS, PRIMARY, FOCUS, BOUNDARIES
from .catalogue_engine import Context, known
from .evidence import Invalid, iso_day

BACKUP=continuity_rules.COMMON|continuity_rules.BACKUP
FIELDS={k:v['fields'] for k,v in contracts.FACTS.items()}
FIELDS.update({k:continuity_rules.FIELDS[k] for k in BACKUP})
KINDS={c:{'catalogue_scope','catalogue_population',PRIMARY[c]}|{k for key in keys for k in FOCUS[key]} for c,keys in REQUIREMENTS.items()}
KINDS['C20']|=BACKUP
PREPERIOD=frozenset()

def validate(fact,raw,case):
    kind=fact['kind']; focus=case['requirement_key']
    allowed={'catalogue_scope','catalogue_population',PRIMARY[case['control']]}|set(FOCUS[focus])
    if focus=='communications_backup': allowed|=BACKUP
    if kind not in allowed: raise Invalid('Evidence belongs to another separate requirement')
    if kind in BACKUP:
        return continuity_rules.validate(fact,raw,{**case,'control':'C27','requirement_key':'backup_coverage'})
    definition=contracts.FACTS[kind]
    from .rules import instant
    from .security_rules import day
    for key,options in definition['choices'].items():
        if fact[key] not in options: raise Invalid('Invalid '+key)
    for key in definition['ints']:
        value=raw.get(key)
        if isinstance(value,str) and value.isascii() and value.isdigit(): value=int(value)
        limit=1000000000 if key in {'objective_seconds','measured_seconds','target_min','target_max','measured','max_hours'} else 5000
        if type(value) is not int or not 0<=value<=limit: raise Invalid('Confirm a bounded nonnegative integer '+key)
        fact[key]=value
    for key,value in list(fact.items()):
        if key.endswith('_sha256'):
            if not re.fullmatch('[0-9a-fA-F]{64}',value): raise Invalid('Expected SHA-256 '+key)
            fact[key]=value.lower()
        if key.endswith('_at'):
            when=instant(value)
            if key!='due_at' and when>instant(fact['at']): raise Invalid('Event occurs after its evidence observation')
        if key.endswith('_on') or key in {'valid_from','valid_until','period_start','period_end','window_start','window_end'}:
            if value in {'open_ended','not_completed'} and key in {'ends_on','completed_on'}: continue
            iso_day(value)
            if key in {'reviewed_on','signed_on','issued_on','checked_on','assessed_on','started_on','completed_on'} and value>day(fact):
                raise Invalid('Event date occurs after its evidence observation')
    for start,end in [('valid_from','valid_until'),('period_start','period_end'),('window_start','window_end'),('requested_at','due_at')]:
        if start in fact and end in fact and fact[start]>fact[end]: raise Invalid('Reversed coverage or deadline')
    if kind=='capacity_target' and fact['target_min']>fact['target_max']: raise Invalid('Reversed capacity bounds')
    if kind=='scheme_action' and (fact['status']=='completed')!=(fact['completed_on']!='not_completed'):
        raise Invalid('Completed actions require their actual completion date')
    return fact

def same(row, other, fields): return all(row[k]==other[k] for k in fields.split())

def evaluate(control,facts,case):
    from .rules import instant
    c=Context(control,facts,case); focus=case['requirement_key']
    for p in c.items:
        i=p['item']; target={'item':i}
        if control=='C01':
            c.emit('entity_scope',p['entity']==case['entity'] and p['authority'] in {c.authority(),'CBN','SEC','NDPC'} and (c.authority()=='mixed' or p['authority']==c.authority()),'Match the entity, service activity, territory and reviewed authority.',[p],target)
            if focus=='permission_reconciliation':
                c.check('permission_record',i,lambda r:same(r,p,'entity authority activity territory') and c.covers(r) and known(r['licence_ref']),'Obtain a matching dated permission record; absence does not prove an unlicensed business.')
                c.check('permission_review',i,lambda r:r['outcome']=='within_scope' and c.text(r,'reviewer legal_basis'),'Obtain a named human perimeter decision; outside/uncertain decisions need legal escalation.')
        elif control=='C05':
            onward=c.rows('transfer_onward',item=i); ids={r['onward'] for r in onward}
            valid=c.in_period(p['occurred_at']) and p['destination'].casefold() not in {'nigeria','ng','unknown'} and ((p['onward_scope']=='included' and bool(ids)) or p['onward_scope']=='none_confirmed' and not ids) and p['onward_count']==len(ids)
            c.emit('transfer_map',valid,'Reconcile recipient, destination, purpose and all onward flows; unknown destinations or omitted onward recipients stay open.',[p]+onward,target)
            for oid in ids:
                rows=c.rows('transfer_onward',item=i,onward=oid)
                c.emit('onward_identity',c.unique(rows) and all(c.in_period(r['occurred_at']) and instant(r['occurred_at'])>=instant(p['occurred_at']) and c.text(r,'recipient destination data_categories purpose') for r in rows),'Reconcile the onward recipient and data/purpose identity.',rows,dict(item=i,onward=oid))
            if focus=='transfer_basis':
                extra=[r for r in c.rows('transfer_onward_basis',item=i) if r['onward'] not in ids]
                if extra: c.emit('onward_reconciliation',False,'Legal mechanisms refer to undeclared onward flows.',extra,target,status='conflict')
                def basis(r,flow):
                    return same(r,flow,'recipient destination purpose') and r['route'] in {'adequacy','safeguard','exception'} and r['review_status']=='confirmed' and c.text(r,'instrument_ref authority_ref reviewed_by') and r['valid_from']<=flow['occurred_at'][:10]<=r['valid_until'] and r['reviewed_on']<=flow['occurred_at'][:10]
                c.check('transfer_basis_record',i,lambda r:basis(r,p),'Match the actual recipient, destination, purpose and pre-transfer reviewed legal mechanism; encryption is insufficient.')
                for oid in ids:
                    flow=c.rows('transfer_onward',item=i,onward=oid)[0]
                    c.check('transfer_onward_basis',i,lambda r:basis(r,flow),'Review the legal mechanism for this onward flow separately.',onward=oid)
        elif control=='C13':
            terms=c.check('supplier_terms',i,lambda r:r['supplier']==p['supplier'] and c.covers(r) and r['assurance_rights']=='present' and r['objective_seconds']>0 and r['signed_on']<=case['start'] and c.text(r,'sla_ref resilience_basis reviewed_by'),'Obtain scoped signed terms, assurance rights and a reviewed resilience objective.')
            if focus=='supplier_operation':
                review=c.check('supplier_review',i,lambda r:r['supplier']==p['supplier'] and r['result']=='supported' and c.text(r,'reviewer report_ref'),'Obtain the named supplier assurance review and exception count.')
                c.check('supplier_exercise',i,lambda r:terms is not None and r['supplier']==p['supplier'] and r['service']==p['critical_service'] and c.in_period(r['performed_at']) and r['participation']=='joint' and r['result']=='recovered' and r['measured_seconds']<=terms['objective_seconds'] and c.text(r,'report_ref'),'Match a joint exercise and measured recovery to the contractual objective; a supplier certificate is insufficient.')
                exceptions=c.rows('supplier_exception',item=i); ids={r['issue'] for r in exceptions}
                ok=review is not None and review['issue_count']==len(ids) and not any(r['issue'] not in ids for r in c.rows('supplier_followup',item=i)) and all(c.unique([r for r in exceptions if r['issue']==x]) and all(known(r['detail']) for r in exceptions if r['issue']==x) for x in ids)
                c.emit('supplier_exceptions',ok,'Reconcile every supplier issue with the reviewed exception count.',c.rows('supplier_review',item=i)+exceptions,target)
                for xid in ids: c.check('supplier_followup',i,lambda r:r['result']=='resolved' and c.text(r,'reviewer evidence_ref') and r['checked_on']>=max(x['at'][:10] for x in exceptions if x['issue']==xid),'Obtain dated verified exception follow-up.',issue=xid)
        elif control=='C16':
            requested=instant(p['requested_at']); due=instant(p['due_at'])
            valid=p['authority']==c.authority() and p['addressee']==case['entity'] and p['deadline_review']=='confirmed' and c.text(p,'deadline_basis request_ref')
            c.emit('regulatory_request',valid,'Review the specific authority, addressee, period, questionnaire hash and deadline. A historical exercise is not a universal filing clock.',[p],target)
            review=c.check('self_assessment_review',i,lambda r:r['authority']==p['authority'] and r['entity']==p['addressee'] and same(r,p,'period_start period_end questionnaire_sha256') and instant(r['approved_at'])>=requested and c.text(r,'approved_by evidence_index_ref'),'Match the reviewed questionnaire and immutable payload to this request.')
            if focus=='self_assessment_submission':
                c.check('regulatory_submission',i,lambda r:review is not None and r['authority']==p['authority'] and r['entity']==p['addressee'] and same(r,p,'period_start period_end questionnaire_sha256') and r['payload_sha256']==review['payload_sha256'] and r['status']=='acknowledged' and instant(review['approved_at'])<=instant(r['submitted_at'])<=due and c.text(r,'acknowledgement_ref channel'),'Obtain a matching acknowledged receipt after approval and within the reviewed deadline; no filing is performed.')
        elif control=='C18':
            c.emit('participant_role',p['participant_role']==c.actor(),'Match the provider/consumer role to this selected API path.',[p],target)
            if focus=='api_data_handling':
                c.check('api_handling',i,lambda r:same(r,p,'path data_classification') and r['transport_protection']==r['storage_protection']=='implemented' and c.text(r,'retention_basis disposal_ref reviewed_by'),'Review classification, storage/transport protection, retention and disposal for this path.')
                rows=c.rows('api_field_trace',item=i); ids={r['field'] for r in rows}
                c.emit('field_coverage',bool(ids) and p['field_count']==len(ids),'Reconcile the complete selected field trace population.',rows,target)
                for fid in ids: c.check('api_field_trace',i,lambda r:r['classification']==p['data_classification'] and r['synthetic']=='yes' and r['result']=='supported' and c.text(r,'transport_ref storage_ref disposal_ref reviewer'),'Require synthetic field traces across transport, storage and disposal.',field=fid)
            else:
                c.check('api_protection',i,lambda r:r['path']==p['path'] and c.in_period(r['tested_at']) and r['configured']=='implemented' and r['result']=='supported' and instant(r['tested_at'])>=instant(r['observed_at']) and c.text(r,'configuration_ref test_ref reviewer'),'Corroborate endpoint configuration with a subsequent attributed test; no active probe is run.')
        elif control=='C19':
            if focus=='algorithm_testing':
                rows=c.rows('algorithm_test',item=i); ids={r['test'] for r in rows}
                c.emit('test_coverage',bool(ids) and p['test_count']==len(ids),'Reconcile all approved release tests.',rows,target)
                for tid in ids: c.check('algorithm_test',i,lambda r:same(r,p,'algorithm release_version') and instant(r['approved_at'])<=instant(r['tested_at'])<instant(p['deployed_at']) and r['expected']==r['actual'] and r['result']=='supported' and c.text(r,'approved_by report_ref expected actual'),'Match release identity, approved pre-launch tests and actual expected outcomes.',test=tid)
            else:
                schedule=c.check('algorithm_schedule',i,lambda r:r['window_start']<=case['start']<=case['end']<=r['window_end'] and c.text(r,'basis reviewed_by'),'Review the actual monitoring window and expected sample count; no cadence is invented.')
                rows=c.rows('algorithm_monitor',item=i); ids={r['sample'] for r in rows}
                c.emit('monitor_coverage',bool(ids) and schedule is not None and p['monitor_count']==schedule['expected_samples']==len(ids),'Reconcile the complete selected monitoring sample population.',rows,target)
                for sid in ids: c.check('algorithm_monitor',i,lambda r:same(r,p,'algorithm release_version') and c.in_period(r['observed_at']) and instant(p['deployed_at'])<=instant(r['observed_at'])<=instant(r['reviewed_at']) and r['reviewer_role']=='independent_qualified' and r['result']=='supported' and c.text(r,'human_reviewer qualification_ref evidence_ref'),'Obtain independent qualified human review of the deployed release.',sample=sid)
        elif control=='C20':
            if focus=='platform_capacity':
                rows=c.rows('capacity_target',item=i); ids=c.population('capacity_population',rows,'metric_count','metric',i)
                extra=[r for r in c.rows('capacity_result',item=i) if r['metric'] not in ids]
                if extra: c.emit('capacity_reconciliation',False,'Results must refer to a declared metric.',extra,target,status='conflict')
                for mid in ids:
                    metric=c.check('capacity_target',i,lambda r:c.covers(r) and c.text(r,'units reviewed_by'),'Obtain reviewed quantitative bounds and units.',metric=mid)
                    c.check('capacity_result',i,lambda r:metric is not None and c.in_period(r['tested_at']) and r['units']==metric['units'] and metric['target_min']<=r['measured']<=metric['target_max'] and r['result']=='completed' and c.text(r,'reviewer report_ref'),'Match measured capacity, units and completed test to the reviewed bounds.',metric=mid)
            elif focus=='platform_assurance':
                objective=c.check('platform_assurance_target',i,lambda r:c.text(r,'scope_ref reviewed_by') and case['start']<=r['period_start']<=r['period_end']<=case['end'] and (r['required_kind']!='design_as_of' or r['period_start']==r['period_end']),'Review the selected system, report kind and assurance period.')
                c.check('platform_assurance_review',i,lambda r:objective is not None and r['system']==p['system'] and r['scope_ref']==objective['scope_ref'] and r['report_kind']==objective['required_kind'] and r['period_start']<=objective['period_start']<=objective['period_end']<=r['period_end'] and (r['report_kind']!='design_as_of' or r['period_start']==r['period_end']) and r['period_end']<=r['issued_on']<=r['reviewed_on'] and r['assessor_role']=='independent' and r['result']=='supported' and c.text(r,'assessor reviewed_by report_ref exclusions'),'Match independent assurance scope, kind, period, exclusions and issue/review dates; a certificate label alone is insufficient.')
    if control=='C20' and focus=='communications_backup':
        backup=[r for r in facts if r['kind'] in BACKUP]
        c.emit('communications_scope',bool(c.items) and {r['item'] for r in c.items}=={r['service'] for r in backup if r['kind']=='continuity_service'} and all(r['communications_scope']=='included' for r in c.items),'Reconcile platform items with the communications service backup population.',backup)
        for finding in continuity_rules.evaluate('C27',backup,{**case,'control':'C27','requirement_key':'backup_coverage'}):
            if finding['check']!='operation': c.findings.append({**finding,'check':'communications_'+finding['check']})
    if control in LATER: LATER[control](c,focus)
    return c.finish()

def requests(facts,findings):
    return [dict(kind=f['check'],request=f['message'],citations=f['citations'],target=f.get('target',{})) for f in findings if f['check']!='operation' and f['status']!='evidenced']

def requirement_sources(control,key,facts=None):
    """Select the actual authority/actor passage, never bind SEC evidence to CBN."""
    scopes=[r for r in facts or [] if r['kind']=='catalogue_scope']
    actor=scopes[0]['actor'] if scopes else None
    authority=scopes[0]['authority'] if scopes else None
    if control=='C01':
        routes={'SEC':contracts.page('S01',157),'NDPC':contracts.page('P01',7)}
        return {routes[authority]} if authority in routes else set(routes.values())
    if control=='C16':
        routes={'CBN':contracts.page('B04',1),'SEC':contracts.page('S06','web')}
        return {routes[authority]} if authority in routes else set(routes.values())
    if control=='C23': return contracts.CHANNEL_SOURCES.get(actor,set().union(*contracts.CHANNEL_SOURCES.values()))
    return {contracts.SOURCES[control][key]}

def resolution(task,baseline,snapshot):
    if any(baseline['case'].get(k)!=snapshot['case'].get(k) for k in ('entity','application','environment','control','requirement_key','start','end')):
        return False,'Retest the same selected entity, service, requirement and period.'
    # Preserve the original evidential history. A new observation can supplement it,
    # never silently replace a failed test, shrink a roster or change a deadline.
    values=lambda rows:{json.dumps({k:v for k,v in r.items() if k not in {'version','locator'}},sort_keys=True) for r in rows}
    if not values(baseline['facts'])<=values(snapshot['facts']):
        return False,'Retain the original population, objectives, identities, deadlines and failed observations before adding fix evidence.'
    immutable={'supplier_terms':('supplier','objective_seconds'), 'capacity_target':('metric','units','target_min','target_max'),
        'regulatory_request':contracts.FACTS['regulatory_request']['fields'],
        'platform_assurance_target':contracts.FACTS['platform_assurance_target']['fields'],
        'usage_statement_request':contracts.FACTS['usage_statement_request']['fields']+('max_hours',),
        'scheme_schedule':('review_count','window_start','window_end'),
        **{kind:contracts.FACTS[kind]['fields']+contracts.FACTS[kind]['ints'] for kind in PRIMARY.values()}}
    for old in baseline['facts']:
        keys=immutable.get(old['kind'])
        if not keys: continue
        identity=('item',)+tuple(k for k in ('metric','request') if k in old)
        candidates=[r for r in snapshot['facts'] if r['kind']==old['kind'] and all(r[k]==old[k] for k in identity)]
        if any(any(r[k]!=old[k] for k in keys) for r in candidates):
            return False,'Changed scope, objective, deadline or required population needs separate human reconsideration.'
    gap=task.gap_snapshot
    matches=[f for f in snapshot['findings'] if f['check']==gap['kind'] and f.get('target',{})==gap.get('target',{})]
    return bool(matches) and all(f['status']=='evidenced' for f in matches),'Same selected requirement and target retested; human review remains mandatory.'

# Implementations below keep provider-specific authority and privacy decisions separate.
LATER={}

def platforms(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']
        c.emit('platform_role',p['service_role']=='daop','This contract covers the Part B DAOP role only.',[p],{'item':i})
        c.check('platform_risk_assessment',i,lambda r:same(r,p,'platform risk') and r['result']=='supported' and c.text(r,'reviewed_by mitigation_ref'),'Match the selected platform and risk to the reviewed mitigation.')
        if focus=='platform_monitoring':
            c.check('platform_risk_monitor',i,lambda r:same(r,p,'platform risk') and c.in_period(r['detected_at']) and instant(r['detected_at'])<=instant(r['reviewed_at']) and r['outcome'] in {'clear','mitigated'} and c.text(r,'detection_ref reviewer mitigation_ref verification_ref'),'Obtain attributed monitoring and verified treatment for this DAOP risk.')

def lending(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']
        c.emit('lender_scope',p['entity']==c.case['entity'] and p['covered_role']==c.actor(),'Match the lending entity and reviewed covered role.',[p],{'item':i})
        if focus=='lending_privacy':
            c.check('lending_privacy_review',i,lambda r:r['processing_scope']==p['processing_scope'] and r['result']=='supported' and c.text(r,'data_map_ref privacy_notice_ref minimisation_ref security_ref reviewed_by'),'Review the actual lending processing scope, minimisation, notice and security evidence.')
        else:
            rows=c.rows('usage_statement_request',item=i); ids=c.population('lending_request_population',rows,'request_count','request',i)
            extra=[r for r in c.rows('usage_statement_response',item=i) if r['request'] not in ids]
            if extra: c.emit('request_reconciliation',False,'Responses refer to undeclared requests.',extra,{'item':i},status='conflict')
            for rid in ids:
                request=c.check('usage_statement_request',i,lambda r:r['request_type']=='usage_statement' and r['deadline_review']=='confirmed' and r['max_hours']>0 and known(r['deadline_basis']),'Review the usage-statement request type and applicable deadline; other request types need their own workflow.',request=rid)
                c.check('usage_statement_response',i,lambda r:request is not None and r['request_type']==request['request_type'] and c.in_period(r['sent_at']) and timedelta(0)<=instant(r['sent_at'])-instant(request['received_at'])<=timedelta(hours=request['max_hours']) and r['completeness']=='complete' and c.text(r,'delivery_ref reviewed_by'),'Match a complete delivered usage statement and elapsed time to its reviewed request deadline.',request=rid)

def channels(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']; role=p['operator_role']
        allowed=contracts.CHANNEL_SOURCES.get(role,set())
        valid=role==c.actor() and p['entity']==c.case['entity'] and (p['channel']=='ATM' and role=='atm_operator' or p['channel']=='POS' and role in {'acquirer','ptsp','terminal_owner','merchant'})
        c.emit('channel_role',valid,'Confirm the actor/channel combination; web/mobile actor branches need a reviewed contract before use.',[p],{'item':i})
        assignment=c.check('channel_assignment',i,lambda r:same(r,p,'channel operator_role entity') and r['subclause_ref'] in allowed and c.covers(r) and c.text(r,'responsibility_ref signed_by'),'Match the signed responsibility assignment to the actor, channel and published source passage.')
        if focus=='channel_operation':
            assets=c.rows('channel_asset',item=i); topics=c.rows('channel_requirement',item=i)
            aids=c.population('channel_population',assets,'asset_count','asset',i)
            tids={r['topic'] for r in topics}; pops=c.rows('channel_population',item=i)
            c.emit('topic_population',bool(tids) and c.unique(pops) and all(r['topic_count']==len(tids) for r in pops),'Reconcile the complete selected channel requirement population.',pops+topics,{'item':i})
            extra=[r for r in c.rows('channel_check',item=i) if r['asset'] not in aids or r['topic'] not in tids]
            if extra: c.emit('channel_reconciliation',False,'Checks must refer to declared assets and requirements.',extra,{'item':i},status='conflict')
            for aid in aids: c.check('channel_asset',i,lambda r:known(r['asset_ref']),'Identify the selected terminal/asset.',asset=aid)
            for tid in tids:
                req=c.check('channel_requirement',i,lambda r:r['subclause_ref'] in allowed and c.text(r,'reviewed_by'),'Review the selected actor-specific source requirement.',topic=tid)
                for aid in aids:
                    c.check('channel_check',i,lambda r:assignment is not None and req is not None and same(r,p,'channel operator_role') and c.in_period(r['performed_at']) and r['result']=='supported' and r['performed_at'][:10]>=req['reviewed_on'] and c.text(r,'evidence_ref reviewer'),'Corroborate every asset/requirement pair with a dated operating check.',asset=aid,topic=tid)

def schemes(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']; isnew=focus=='new_product_review'
        c.emit('scheme_role',p['change_kind']==('new' if isnew else 'existing'),'Match the scheme-board product version and selected new/existing workflow.',[p],{'item':i})
        rows=c.rows('scheme_review',item=i); ids={r['review'] for r in rows}
        c.emit('review_population',bool(ids),'Obtain the selected board risk reviews.',rows,{'item':i})
        schedule=None
        if not isnew:
            schedule=c.check('scheme_schedule',i,lambda r:r['window_start']<=c.case['start']<=c.case['end']<=r['window_end'] and r['review_count']==len(ids) and c.text(r,'basis reviewed_by'),'Reconcile the customer-reviewed existing-product review schedule; no cadence is inferred.')
        for rid in ids:
            review=c.check('scheme_review',i,lambda r:same(r,p,'scheme board product_version') and r['result']=='supported' and (instant(r['reviewed_at'])<instant(p['launched_at']) if isnew else schedule is not None and schedule['window_start']<=r['reviewed_at'][:10]<=schedule['window_end']) and c.text(r,'minutes_ref risk_register_ref'),'Match board minutes and risk register to the product version and pre-launch/scheduled review.',review=rid)
            actions=c.rows('scheme_action',item=i,review=rid); aids={r['action'] for r in actions}
            c.emit('action_population',review is not None and review['action_count']==len(aids),'Reconcile all actions from this board review.',actions,{'item':i,'review':rid})
            for aid in aids: c.check('scheme_action',i,lambda r:review is not None and r['status']=='completed' and review['reviewed_at'][:10]<=r['completed_on']<=r['due_on'] and c.text(r,'owner verification_ref verified_by'),'Obtain timely, dated and verified board-action completion.',review=rid,action=aid)
        extra=[r for r in c.rows('scheme_action',item=i) if r['review'] not in ids]
        if extra: c.emit('scheme_reconciliation',False,'Actions refer to undeclared reviews.',extra,{'item':i},status='conflict')

def cards(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']
        scope=c.check('card_scope_review',i,lambda r:same(r,p,'path system') and r['scope_status']=='included' and p['relation']!='excluded' and r['impact_review']=='confirmed' and c.text(r,'criteria_ref reviewed_by'),'Confirm included card-data or security-impacting paths. Tokenisation alone cannot justify exclusion; exclusion requires separate professional review.')
        if focus=='segmentation_review':
            decision=c.check('segmentation_decision',i,lambda r:r['segmentation_required']=='yes' and c.text(r,'rationale criteria_ref reviewed_by'),'Review the selected segmentation requirement; no/not-required decisions remain human applicability decisions.')
            rows=c.rows('segmentation_boundary',item=i); ids=c.population('segmentation_population',rows,'boundary_count','boundary',i)
            extra=[r for r in c.rows('segmentation_test',item=i) if r['boundary'] not in ids]
            if extra: c.emit('segmentation_reconciliation',False,'Tests refer to undeclared network boundaries.',extra,{'item':i},status='conflict')
            for bid in ids:
                boundary=c.check('segmentation_boundary',i,lambda r:c.text(r,'source_zone target_zone') and r['source_zone']!=r['target_zone'],'Identify both sides and latest change of this boundary.',boundary=bid)
                c.check('segmentation_test',i,lambda r:scope is not None and decision is not None and boundary is not None and same(r,boundary,'source_zone target_zone') and c.in_period(r['tested_at']) and instant(r['tested_at'])>=instant(boundary['changed_at']) and r['result']=='isolated' and r['synthetic']=='yes' and c.text(r,'test_ref reviewer'),'Corroborate isolation after the selected change using synthetic test evidence; this is not PCI certification.',boundary=bid)

def custody_hash(row):
    payload={k:row[k] for k in ('item','release','record_sha256','sequence','prior_sha256','operator','at','event_ref')}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def records(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']
        if focus=='retention_preservation':
            c.check('records_retention_rule',i,lambda r:r['actor_review']=='confirmed' and c.covers(r) and c.text(r,'trigger retention_basis duration_label authority_ref reviewed_by'),'Review the privacy-side retention trigger and duration basis; provider-specific Cybercrimes durations are not activated.')
            holds=c.rows('preservation_hold',item=i); dispositions=c.rows('records_disposition',item=i)
            pops=c.rows('record_hold_population',item=i)
            c.emit('hold_population',c.unique(pops) and all(r['hold_count']==len({h['hold_ref'] for h in holds}) and known(r['scope_basis']) for r in pops),'Explicitly reconcile all preservation holds, including a documented zero count.',pops+holds,{'item':i})
            c.emit('disposition_population',bool(dispositions),'Obtain actual dated preservation/deletion observations; a policy alone is insufficient.',dispositions,{'item':i})
            for hold in holds:
                c.emit('hold_authority',c.unique([h for h in holds if h['hold_ref']==hold['hold_ref']]) and hold['status']!='uncertain' and (hold['status']!='released' or hold['ends_on']!='open_ended') and c.text(hold,'hold_ref authority_ref reviewed_by') and (hold['ends_on']=='open_ended' or hold['ends_on']>=hold['started_on']),'Review the hold authority, release state and coverage dates.',[hold],{'item':i,'hold_ref':hold['hold_ref']})
            for row in dispositions:
                conflict=any(row['disposition']=='deleted' and h['started_on']<=row['occurred_at'][:10] and (h['ends_on']=='open_ended' or row['occurred_at'][:10]<=h['ends_on']) for h in holds)
                c.emit('hold_preservation',c.in_period(row['occurred_at']) and row['disposition'] in {'preserved','deleted'} and not conflict and c.text(row,'ticket reviewer'),'Reconcile disposition observations with every recorded hold; deletion during preservation is an observed gap.',[row]+holds,{'item':i,'ticket':row['ticket']},status='observed_gap' if conflict else 'unknown')
        else:
            rows=c.rows('release_authority',item=i); ids=c.population('release_population',rows,'release_count','release',i)
            extra=[r for k in ('record_delivery','custody_event') for r in c.rows(k,item=i) if r['release'] not in ids]
            if extra: c.emit('release_reconciliation',False,'Delivery/chain records refer to undeclared releases.',extra,{'item':i},status='conflict')
            for rid in ids:
                authority=c.check('release_authority',i,lambda r:r['custody_count']>=2 and c.text(r,'recipient scope_ref purpose authorised_by authority_ref'),'Obtain scoped release authority and declared custody-event count.',release=rid)
                c.check('record_delivery',i,lambda r:authority is not None and same(r,authority,'recipient scope_ref record_sha256') and instant(r['released_at'])>=instant(authority['authorised_at']) and r['minimised']=='yes' and c.text(r,'delivery_ref actor'),'Match the minimised delivery recipient, scope and content digest to prior authority.',release=rid)
                events=c.rows('custody_event',item=i,release=rid); ordered=sorted(events,key=lambda r:r['sequence'])
                valid=authority is not None and len(events)==authority['custody_count'] and [r['sequence'] for r in ordered]==list(range(1,len(events)+1))
                previous='0'*64; last=None
                for row in ordered:
                    current=instant(row['at']); valid=valid and authority is not None and row['record_sha256']==authority['record_sha256'] and current>=instant(authority['authorised_at']) and row['prior_sha256']==previous and row['event_sha256']==custody_hash(row) and c.text(row,'operator event_ref') and (last is None or current>last)
                    previous=row['event_sha256']; last=current
                c.emit('custody_chain',valid,'Validate declared event count, ordered sequence and canonical SHA-256 links. This checks internal integrity, not independent authenticity.',events,{'item':i,'release':rid})

def custodians(c,focus):
    from .rules import instant
    for p in c.items:
        i=p['item']
        approval=c.check('custody_approval',i,lambda r:r['entity']==c.case['entity']==p['custodian'] and r['service']==p['service'] and r['role']=='custodian' and c.covers(r) and c.text(r,'approval_ref reviewed_by'),'Match the custodian approval to this entity, service and dated scope; DAOP evidence alone is insufficient.')
        if focus=='custody_scope':
            rows=c.rows('custody_entitlement',item=i); pairs={(r['account'],r['permission']) for r in rows}; pops=c.rows('custody_access_population',item=i)
            c.emit('entitlement_population',bool(pairs) and c.unique(pops) and all(r['entitlement_count']==len(pairs) for r in pops),'Reconcile the full selected account-permission population.',rows+pops,{'item':i})
            for account,permission in pairs:
                ent=c.check('custody_entitlement',i,lambda r:c.text(r,'account permission'),'Identify the account, permission and supplier/internal audience.',account=account,permission=permission)
                review=c.check('custody_access_review',i,lambda r:ent is not None and instant(r['decided_at'])>=instant(ent['granted_at']) and r['action'] in {'retain','remove'} and c.text(r,'reviewer reason'),'Obtain an attributable decision after the entitlement grant.',account=account,permission=permission)
                if review and review['action']=='remove': c.check('custody_removal',i,lambda r:instant(r['effective_at'])>=instant(review['decided_at']) and r['observed_state']=='absent','Corroborate effective removal with a later absence observation.',account=account,permission=permission)
            extra=[r for k in ('custody_access_review','custody_removal') for r in c.rows(k,item=i) if (r['account'],r['permission']) not in pairs]
            if extra: c.emit('access_reconciliation',False,'Decisions/removals refer to undeclared entitlements.',extra,{'item':i},status='conflict')
        else:
            c.check('custody_safeguard',i,lambda r:approval is not None and r['supplier']==p['supplier'] and r['confidentiality_state']=='implemented' and c.text(r,'access_review_ref security_review_ref reviewed_by'),'Obtain supplier-specific confidentiality, access and security review evidence.')
            rows=c.rows('custody_risk',item=i); ids=c.population('custody_risk_population',rows,'risk_count','risk',i)
            for rid in ids:
                c.check('custody_risk',i,lambda r:c.text(r,'threat owner'),'Identify the custody supplier risk and accountable owner.',risk=rid)
                review=c.check('custody_risk_review',i,lambda r:r['result']=='supported' and c.text(r,'reviewer mitigation_ref'),'Obtain the scoped custody supplier risk assessment.',risk=rid)
                exceptions=c.rows('custody_exception',item=i,risk=rid); xids={r['issue'] for r in exceptions}
                extras=[r for r in c.rows('custody_exception_followup',item=i,risk=rid) if r['issue'] not in xids]
                c.emit('custody_exceptions',review is not None and review['issue_count']==len(xids) and not extras,'Reconcile every custody-risk exception and follow-up.',c.rows('custody_risk_review',item=i,risk=rid)+exceptions+extras,{'item':i,'risk':rid})
                for xid in xids: c.check('custody_exception_followup',i,lambda r:r['result']=='resolved' and r['checked_on']>=max(x['at'][:10] for x in exceptions if x['issue']==xid) and c.text(r,'reviewer evidence_ref'),'Obtain verified dated resolution of this custody exception.',risk=rid,issue=xid)
            extras=[r for k in ('custody_risk_review','custody_exception','custody_exception_followup') for r in c.rows(k,item=i) if r['risk'] not in ids]
            if extras: c.emit('risk_reconciliation',False,'Custody evidence refers to undeclared risks.',extras,{'item':i},status='conflict')

LATER.update(C21=platforms,C22=lending,C23=channels,C24=schemes,C25=cards,C28=records,C29=custodians)
