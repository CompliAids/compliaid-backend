"""Fictional evidence only. Stable identifiers make adversarial mutations readable."""
from backend.catalogue_contracts import ACTORS, AUTHORITIES

SCOPE=dict(entity='Fictional Catalogue Ltd',application='Fictional service',environment='test',start='2026-06-01',end='2026-06-30')
AT='2026-06-20T18:00:00+01:00'
def packet(control,focus,scope=None):
    s=scope or SCOPE; rows=[]
    def f(kind,**values):
        row=dict(kind=kind,at=AT,**{k:s[k] for k in ('entity','application','environment')})
        row.update(values); rows.append(row); return row
    actor={'C01':'regulated_entity','C05':'controller','C13':'bank','C16':'bank','C18':'api_provider','C19':'robo_adviser','C20':'controller','C21':'daop','C22':'lender','C23':'acquirer','C24':'scheme_board','C25':'card_environment_owner','C28':'controller','C29':'custodian'}[control]
    authority={'C01':'SEC','C05':'NDPC','C13':'CBN','C16':'CBN','C18':'CBN','C19':'SEC','C20':'customer_security','C21':'SEC','C22':'FCCPC','C23':'CBN','C24':'CBN','C25':'customer_card_scope','C28':'NDPC','C29':'SEC'}[control]
    dates=dict(valid_from=s['start'],valid_until=s['end'])
    f('catalogue_scope',actor=actor,authority=authority,owner='Fictional owner',scope_basis='Fictional reviewed boundary',reviewed_by='Fictional scope reviewer',reviewed_on='2026-06-01',review_status='confirmed',**dates)
    f('catalogue_population',scope_basis='Fictional full selected inventory',item_count=1)
    def item(kind,**values): return f(kind,item='I1',**values)
    if control=='C01':
        item('perimeter_service',entity=s['entity'],activity='Fictional regulated service',territory='Nigeria',authority=authority)
        if focus=='permission_reconciliation':
            item('permission_record',entity=s['entity'],authority=authority,licence_ref='FICTIONAL-LICENCE',activity='Fictional regulated service',territory='Nigeria',**dates)
            item('permission_review',reviewer='Fictional counsel',reviewed_on='2026-06-01',outcome='within_scope',legal_basis='Fictional scope memorandum')
    elif control=='C05':
        item('transfer_flow',recipient='Fictional recipient',destination='Ghana',data_categories='Synthetic profile',purpose='Fictional analysis',occurred_at='2026-06-10T09:00:00+01:00',onward_scope='included',onward_count=1)
        item('transfer_onward',onward='O1',recipient='Fictional onward recipient',destination='Kenya',data_categories='Synthetic profile',purpose='Fictional hosting',occurred_at='2026-06-11T09:00:00+01:00')
        if focus=='transfer_basis':
            common=dict(route='safeguard',instrument_ref='Fictional reviewed instrument',authority_ref='Fictional legal memorandum',reviewed_by='Fictional counsel',reviewed_on='2026-06-01',review_status='confirmed',**dates)
            item('transfer_basis_record',recipient='Fictional recipient',destination='Ghana',purpose='Fictional analysis',**common)
            item('transfer_onward_basis',onward='O1',recipient='Fictional onward recipient',destination='Kenya',purpose='Fictional hosting',**common)
    elif control=='C13':
        item('supplier_dependency',supplier='Fictional supplier',critical_service='Fictional hosting',relationship='Outsourcing')
        item('supplier_terms',supplier='Fictional supplier',signed_on='2026-01-01',sla_ref='FICTIONAL-SLA',assurance_rights='present',resilience_basis='Fictional recovery objective',reviewed_by='Fictional reviewer',reviewed_on='2026-06-01',objective_seconds=300,**dates)
        if focus=='supplier_operation':
            item('supplier_review',supplier='Fictional supplier',reviewer='Fictional reviewer',reviewed_on='2026-06-15',result='supported',report_ref='FICTIONAL-REPORT',issue_count=0)
            item('supplier_exercise',supplier='Fictional supplier',service='Fictional hosting',performed_at='2026-06-16T09:00:00+01:00',participation='joint',result='recovered',report_ref='FICTIONAL-EXERCISE',measured_seconds=120)
    elif control=='C16':
        item('regulatory_request',authority=authority,addressee=s['entity'],period_start=s['start'],period_end=s['end'],questionnaire_sha256='1'*64,request_ref='FICTIONAL-REQUEST',requested_at='2026-06-01T09:00:00+01:00',due_at='2026-06-19T17:00:00+01:00',deadline_review='confirmed',deadline_basis='Fictional reviewed request, not a statutory date')
        item('self_assessment_review',authority=authority,entity=s['entity'],period_start=s['start'],period_end=s['end'],questionnaire_sha256='1'*64,payload_sha256='2'*64,evidence_index_ref='FICTIONAL-INDEX',approved_by='Fictional signatory',approved_at='2026-06-17T09:00:00+01:00')
        if focus=='self_assessment_submission': item('regulatory_submission',authority=authority,entity=s['entity'],period_start=s['start'],period_end=s['end'],questionnaire_sha256='1'*64,payload_sha256='2'*64,acknowledgement_ref='FICTIONAL-ACK',submitted_at='2026-06-18T09:00:00+01:00',channel='Fictional portal receipt',status='acknowledged')
    elif control=='C18':
        item('api_path',path='/fictional/profile',participant_role=actor,data_classification='Synthetic restricted',field_count=1)
        if focus=='api_data_handling':
            item('api_handling',path='/fictional/profile',data_classification='Synthetic restricted',transport_protection='implemented',storage_protection='implemented',retention_basis='Fictional schedule',disposal_ref='FICTIONAL-DISPOSAL',reviewed_by='Fictional reviewer',reviewed_on='2026-06-01')
            item('api_field_trace',field='synthetic_id',classification='Synthetic restricted',transport_ref='FICTIONAL-TLS',storage_ref='FICTIONAL-STORE',disposal_ref='FICTIONAL-DELETE',synthetic='yes',reviewer='Fictional tester',result='supported')
        else: item('api_protection',path='/fictional/profile',configured='implemented',configuration_ref='FICTIONAL-CONFIG',observed_at='2026-06-10T09:00:00+01:00',tested_at='2026-06-11T09:00:00+01:00',result='supported',test_ref='FICTIONAL-TEST',reviewer='Fictional tester')
    elif control=='C19':
        item('algorithm_release',algorithm='Fictional allocator',release_version='v1',deployed_at='2026-06-10T09:00:00+01:00',test_count=1,monitor_count=1)
        if focus=='algorithm_testing': item('algorithm_test',algorithm='Fictional allocator',release_version='v1',test='T1',approved_by='Fictional test lead',approved_at='2026-06-01T09:00:00+01:00',tested_at='2026-06-02T09:00:00+01:00',expected='Synthetic balanced allocation',actual='Synthetic balanced allocation',result='supported',report_ref='FICTIONAL-TEST')
        else:
            item('algorithm_schedule',window_start=s['start'],window_end=s['end'],basis='Fictional approved review window',reviewed_by='Fictional review lead',expected_samples=1)
            item('algorithm_monitor',algorithm='Fictional allocator',release_version='v1',sample='S1',observed_at='2026-06-11T09:00:00+01:00',reviewed_at='2026-06-12T09:00:00+01:00',human_reviewer='Fictional independent reviewer',reviewer_role='independent_qualified',qualification_ref='FICTIONAL-QUALIFICATION',result='supported',evidence_ref='FICTIONAL-MONITOR')
    elif control=='C20':
        item('platform_service',system='Fictional platform',criticality='Critical',communications_scope='included')
        if focus=='platform_capacity':
            item('capacity_population',scope_basis='Fictional full selected metric set',metric_count=1)
            item('capacity_target',metric='latency',units='ms',reviewed_by='Fictional lead',target_min=0,target_max=100,**dates)
            item('capacity_result',metric='latency',units='ms',tested_at='2026-06-15T09:00:00+01:00',reviewer='Fictional tester',report_ref='FICTIONAL-LOAD',result='completed',measured=50)
        elif focus=='platform_assurance':
            item('platform_assurance_target',scope_ref='FICTIONAL-SYSTEM',required_kind='operating_period',period_start=s['start'],period_end='2026-06-15',reviewed_by='Fictional lead')
            item('platform_assurance_review',system='Fictional platform',scope_ref='FICTIONAL-SYSTEM',report_kind='operating_period',assessor='Fictional assessor',assessor_role='independent',period_start=s['start'],period_end='2026-06-15',issued_on='2026-06-16',reviewed_on='2026-06-17',reviewed_by='Fictional lead',report_ref='FICTIONAL-ASSURANCE',exclusions='none_confirmed',result='supported')
        else:
            f('continuity_scope',owner='Fictional lead',scope_basis='Fictional communications boundary',basis_type='voluntary')
            f('continuity_population',scope_basis='Fictional full selected service set',service_count=1)
            f('continuity_service',service='I1',criticality='Critical',owner='Fictional lead',component_count=1)
            f('continuity_component',service='I1',component='messages',role='primary',location='Fictional message store')
            f('backup_policy',service='I1',component='messages',policy_ref='FICTIONAL-BP',requirement='required',retention_basis='Fictional reviewed retention',reviewed_by='Fictional lead',reviewed_on='2026-06-01',max_age_minutes=120,**dates)
            f('backup_observation',service='I1',component='messages',policy_ref='FICTIONAL-BP',snapshot='FICTIONAL-SNAP',completed_at='2026-06-20T09:00:00+01:00',observed_at='2026-06-20T10:00:00+01:00',result='successful',monitor_ref='FICTIONAL-MONITOR')
            f('backup_restore_check',service='I1',component='messages',snapshot='FICTIONAL-SNAP',checked_at='2026-06-20T11:00:00+01:00',restore_result='restored',integrity_result='matched',checker='Fictional verifier',check_ref='FICTIONAL-RESTORE')
    elif control=='C21':
        item('asset_platform_risk',platform='Fictional DAOP',service_role='daop',risk='R1',threat='Fictional unauthorised change',owner='Fictional lead')
        item('platform_risk_assessment',platform='Fictional DAOP',risk='R1',reviewed_by='Fictional assessor',reviewed_on='2026-06-10',mitigation_ref='FICTIONAL-CONTROL',result='supported')
        if focus=='platform_monitoring': item('platform_risk_monitor',platform='Fictional DAOP',risk='R1',detection_ref='FICTIONAL-DETECTION',detected_at='2026-06-11T09:00:00+01:00',reviewed_at='2026-06-12T09:00:00+01:00',reviewer='Fictional analyst',outcome='mitigated',mitigation_ref='FICTIONAL-CONTROL',verification_ref='FICTIONAL-CHECK')
    elif control=='C22':
        item('lending_service',entity=s['entity'],channel='Fictional lending app',processing_scope='Synthetic borrower data',covered_role='lender')
        if focus=='lending_privacy': item('lending_privacy_review',processing_scope='Synthetic borrower data',data_map_ref='FICTIONAL-MAP',privacy_notice_ref='FICTIONAL-NOTICE',minimisation_ref='FICTIONAL-MINIMISATION',security_ref='FICTIONAL-SECURITY',reviewed_by='Fictional reviewer',reviewed_on='2026-06-01',result='supported')
        else:
            item('lending_request_population',scope_basis='Fictional full selected usage requests',request_count=1)
            item('usage_statement_request',request='Q1',request_type='usage_statement',received_at='2026-06-10T09:00:00+01:00',deadline_review='confirmed',deadline_basis='Fictional reviewed request clock',max_hours=24)
            item('usage_statement_response',request='Q1',request_type='usage_statement',sent_at='2026-06-11T08:59:59+01:00',delivery_ref='FICTIONAL-DELIVERY',completeness='complete',reviewed_by='Fictional reviewer')
    elif control=='C23':
        from backend.catalogue_contracts import page
        ref=page('B07',14)
        item('payment_channel',channel='POS',operator_role='acquirer',entity=s['entity'])
        item('channel_assignment',channel='POS',operator_role='acquirer',entity=s['entity'],subclause_ref=ref,responsibility_ref='FICTIONAL-RESPONSIBILITY',signed_by='Fictional signatory',**dates)
        if focus=='channel_operation':
            item('channel_population',scope_basis='Fictional full selected terminal/requirement population',asset_count=1,topic_count=1)
            item('channel_asset',asset='A1',asset_ref='FICTIONAL-TERMINAL')
            item('channel_requirement',topic='T1',subclause_ref=ref,reviewed_by='Fictional reviewer',reviewed_on='2026-06-01')
            item('channel_check',channel='POS',operator_role='acquirer',asset='A1',topic='T1',performed_at='2026-06-10T09:00:00+01:00',result='supported',evidence_ref='FICTIONAL-CHECK',reviewer='Fictional tester')
    elif control=='C24':
        item('scheme_product',scheme='Fictional scheme',board='Fictional board',product_version='v1',change_kind='new' if focus=='new_product_review' else 'existing',launched_at='2026-06-15T09:00:00+01:00')
        if focus=='existing_product_review': item('scheme_schedule',window_start=s['start'],window_end=s['end'],basis='Fictional reviewed board cycle',reviewed_by='Fictional secretary',review_count=1)
        item('scheme_review',scheme='Fictional scheme',board='Fictional board',product_version='v1',review='BR1',reviewed_at='2026-06-10T09:00:00+01:00',minutes_ref='FICTIONAL-MINUTES',risk_register_ref='FICTIONAL-RISKS',result='supported',action_count=1)
        item('scheme_action',review='BR1',action='A1',owner='Fictional owner',due_on='2026-06-14',status='completed',completed_on='2026-06-12',verification_ref='FICTIONAL-VERIFICATION',verified_by='Fictional verifier')
    elif control=='C25':
        item('card_data_path',path='Fictional token gateway',system='Fictional payment gateway',relation='can_affect',tokenised='yes')
        item('card_scope_review',path='Fictional token gateway',system='Fictional payment gateway',scope_status='included',exclusion_basis='none',impact_review='confirmed',criteria_ref='Fictional selected professional criteria',reviewed_by='Fictional professional',reviewed_on='2026-06-01')
        if focus=='segmentation_review':
            item('segmentation_decision',segmentation_required='yes',rationale='Fictional selected isolation boundary',criteria_ref='Fictional selected criteria',reviewed_by='Fictional professional',reviewed_on='2026-06-01')
            item('segmentation_population',scope_basis='Fictional full selected boundary population',boundary_count=1)
            item('segmentation_boundary',boundary='N1',source_zone='Fictional app zone',target_zone='Fictional card zone',changed_at='2026-06-10T09:00:00+01:00')
            item('segmentation_test',boundary='N1',source_zone='Fictional app zone',target_zone='Fictional card zone',tested_at='2026-06-11T09:00:00+01:00',result='isolated',synthetic='yes',test_ref='FICTIONAL-TEST',reviewer='Fictional tester')
    elif control=='C28':
        item('record_class',record_type='Synthetic processing records',holder='Fictional records owner',processing_purpose='Fictional service')
        if focus=='retention_preservation':
            item('records_retention_rule',trigger='Fictional closure',retention_basis='Fictional reviewed privacy basis',duration_label='Customer-reviewed duration, not a statutory default',authority_ref='FICTIONAL-MEMO',actor_review='confirmed',reviewed_by='Fictional counsel',reviewed_on='2026-06-01',**dates)
            item('preservation_hold',hold_ref='H1',status='active',started_on='2026-06-01',ends_on='open_ended',authority_ref='FICTIONAL-HOLD',reviewed_by='Fictional counsel')
            item('record_hold_population',scope_basis='Fictional full selected hold inventory',hold_count=1)
            item('records_disposition',disposition='preserved',occurred_at='2026-06-15T09:00:00+01:00',ticket='FICTIONAL-PRESERVATION',reviewer='Fictional records reviewer')
        else:
            item('release_population',scope_basis='Fictional full selected release inventory',release_count=1)
            item('release_authority',release='D1',recipient='Fictional authorised recipient',scope_ref='FICTIONAL-REDACTED-SCOPE',purpose='Fictional authorised request',authorised_by='Fictional authority reviewer',authority_ref='FICTIONAL-AUTHORITY',authorised_at='2026-06-10T09:00:00+01:00',record_sha256='3'*64,custody_count=2)
            item('record_delivery',release='D1',recipient='Fictional authorised recipient',scope_ref='FICTIONAL-REDACTED-SCOPE',record_sha256='3'*64,released_at='2026-06-11T09:00:00+01:00',minimised='yes',delivery_ref='FICTIONAL-DELIVERY',actor='Fictional sender')
            from backend.catalogue_rules import custody_hash
            previous='0'*64
            for seq in (1,2):
                row=item('custody_event',release='D1',record_sha256='3'*64,prior_sha256=previous,event_sha256='0'*64,operator='Fictional operator',event_ref='FICTIONAL-EVENT-'+str(seq),sequence=seq,at=f'2026-06-11T{seq+9}:00:00+01:00')
                row['event_sha256']=custody_hash(row); previous=row['event_sha256']
    elif control=='C29':
        item('custody_dependency',custodian=s['entity'],service='Fictional custody',supplier='Fictional supplier',access_scope='Synthetic client metadata')
        item('custody_approval',entity=s['entity'],service='Fictional custody',role='custodian',approval_ref='FICTIONAL-APPROVAL',reviewed_by='Fictional counsel',**dates)
        if focus=='custody_scope':
            item('custody_access_population',scope_basis='Fictional full selected access snapshot',entitlement_count=1)
            item('custody_entitlement',account='synthetic-vendor',permission='read_synthetic_metadata',audience='supplier',granted_at='2026-06-01T09:00:00+01:00')
            item('custody_access_review',account='synthetic-vendor',permission='read_synthetic_metadata',reviewer='Fictional reviewer',action='remove',reason='Fictional engagement ended',decided_at='2026-06-10T09:00:00+01:00')
            item('custody_removal',account='synthetic-vendor',permission='read_synthetic_metadata',effective_at='2026-06-11T09:00:00+01:00',observed_state='absent')
        else:
            item('custody_safeguard',supplier='Fictional supplier',confidentiality_state='implemented',access_review_ref='FICTIONAL-ACCESS',security_review_ref='FICTIONAL-SECURITY',reviewed_by='Fictional reviewer',reviewed_on='2026-06-01')
            item('custody_risk_population',scope_basis='Fictional full selected supplier risks',risk_count=1)
            item('custody_risk',risk='R1',threat='Fictional supplier access',owner='Fictional risk owner')
            item('custody_risk_review',risk='R1',assessed_on='2026-06-10',reviewer='Fictional assessor',result='supported',mitigation_ref='FICTIONAL-MITIGATION',issue_count=0)
    return rows

def confirmed(rows,case):
    from backend.rules import validate_fact
    facts=[]
    for n,row in enumerate(rows,1):
        raw={**row,'version':'fictional-version','locator':f'record:{n}'}
        facts.append(validate_fact(raw,case,{('fictional-version',f'record:{n}')}))
    return facts
