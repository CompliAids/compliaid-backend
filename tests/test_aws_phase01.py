"""AWS-01 bounded-scope and unknown-evidence regressions. No AWS traffic."""
import json
import os
from types import SimpleNamespace
from unittest.mock import Mock,patch
from botocore.exceptions import ClientError
from django.test import SimpleTestCase
from backend import aws_provider as aws,live_posture
from .test_company_workflow_live import CompanyWorkflowLiveTests

class AWS01PolicyTests(SimpleTestCase):
    def test_initial_policy_contains_only_selected_metadata_calls(self):
        actions=aws.policy_for(['IAM','S3'])['Statement'][0]['Action']
        self.assertEqual(set(actions),{'sts:GetCallerIdentity','iam:ListUsers','iam:ListMFADevices','s3:ListAllMyBuckets','s3:GetAccountPublicAccessBlock','s3:GetEncryptionConfiguration','s3:GetBucketPublicAccessBlock'})
        self.assertNotIn('iam:GetCredentialReport',aws.ACTIONS)
        self.assertNotIn('config:DescribeConfigurationRecorders',aws.ACTIONS)

    def test_unknown_service_rejected_before_policy_generation(self):
        with self.assertRaises(aws.CollectionError):aws.policy_for(['Secrets Manager'])

    def test_all_services_union_retains_supported_read_operations(self):
        self.assertEqual(set(aws.policy_for(sorted(aws.SERVICES))['Statement'][0]['Action']),set(aws.ACTIONS))
        self.assertTrue(all(a.split(':')[1].startswith(('Get','List','Describe')) for a in aws.ACTIONS))

    def test_customer_template_only_creates_role_with_exact_trust(self):
        principal='arn:aws:iam::123456789012:role/Collector'
        with patch.dict(os.environ,COMPLIAID_AWS_PRINCIPAL_ARN=principal):t=aws.template('unique-development-id',['IAM','S3'])
        self.assertEqual(len(t['Resources']),1)
        role=t['Resources']['CompliAidEvidenceRole'];self.assertEqual(role['Type'],'AWS::IAM::Role')
        trust=role['Properties']['AssumeRolePolicyDocument']['Statement'][0]
        self.assertEqual(trust['Principal'],{'AWS':principal})
        self.assertEqual(trust['Condition'],{'StringEquals':{'sts:ExternalId':'unique-development-id'}})
        self.assertEqual(role['Properties']['Policies'][0]['PolicyDocument'],aws.policy_for(['IAM','S3']))
        self.assertNotIn('ManagedPolicyArns',role['Properties'])

    def test_session_policy_is_narrowed_to_connection_selection(self):
        base,target=Mock(),Mock();sts=base.client.return_value
        principal='arn:aws:iam::999999999999:role/Collector'
        sts.get_caller_identity.return_value={'Arn':principal}
        sts.assume_role.return_value={'Credentials':{'AccessKeyId':'fictional','SecretAccessKey':'fictional','SessionToken':'fictional'}}
        target.client.return_value.get_caller_identity.return_value={'Account':'123456789012','Arn':'arn:aws:sts::123456789012:assumed-role/Evidence/fixture'}
        c=SimpleNamespace(pk='development',external_id='unique',config={'role_arn':'arn:aws:iam::123456789012:role/Evidence','resources':['IAM','S3']})
        with patch.dict(os.environ,COMPLIAID_AWS_PRINCIPAL_ARN=principal),patch('backend.aws_provider.boto3.Session',side_effect=[base,target]):aws.session(c)
        self.assertEqual(json.loads(sts.assume_role.call_args.kwargs['Policy']),aws.policy_for(['IAM','S3']))

class AWS01CoverageTests(SimpleTestCase):
    def collect(self,clients,services):
        session=SimpleNamespace(client=lambda service,**kwargs:clients[service])
        connection=SimpleNamespace(config={'regions':['eu-north-1'],'resources':services})
        with patch('backend.aws_provider.session',return_value=(session,{'account_id':'123456789012'})):return aws.collect(connection)

    def test_denied_services_never_pass_posture_or_approve_controls(self):
        def denied(**kwargs):raise ClientError({'Error':{'Code':'AccessDenied'}},'Read')
        result=self.collect({'iam':SimpleNamespace(list_users=denied),'s3control':SimpleNamespace(get_public_access_block=denied),'s3':SimpleNamespace(list_buckets=denied)},['IAM','S3'])
        self.assertFalse(result['complete']);self.assertFalse(result['controls_approved'])
        self.assertEqual(live_posture.aws_evaluation(result)['counts']['Passed'],0)
        self.assertTrue(all(r['status']=='not_collected' for r in result['coverage']))

    def test_nested_mfa_truncation_marks_collection_partial(self):
        client=SimpleNamespace(list_users=lambda **kw:{'Users':[{'Arn':'fixture-user','UserName':'fixture'}]},list_mfa_devices=lambda **kw:{'MFADevices':[{}],'IsTruncated':True})
        result=self.collect({'iam':client},['IAM'])
        self.assertFalse(result['complete']);self.assertEqual(result['coverage'][0]['status'],'partial')
        self.assertFalse(result['records'][0]['mfa_coverage_complete'])

    def test_s3_continuation_marks_collection_partial(self):
        flags={k:True for k in live_posture.BPA}
        result=self.collect({'s3control':SimpleNamespace(get_public_access_block=lambda **kw:{'PublicAccessBlockConfiguration':flags}),'s3':SimpleNamespace(list_buckets=lambda **kw:{'Buckets':[],'ContinuationToken':'next-page'})},['S3'])
        self.assertFalse(result['complete']);self.assertEqual(result['coverage'][-1]['status'],'partial')

    def test_empty_snapshot_and_disabled_service_do_not_pass(self):
        self.assertEqual(live_posture.aws_evaluation({'records':[],'identity':{'account_id':'123456789012'}})['counts']['Passed'],0)
        def disabled(**kwargs):raise ClientError({'Error':{'Code':'InvalidAccessException'}},'GetFindings')
        result=self.collect({'securityhub':SimpleNamespace(get_findings=disabled)},['Security Hub'])
        self.assertFalse(result['complete']);self.assertEqual(result['coverage'][0]['status'],'not_collected')

class AWS01IntegrationTests(CompanyWorkflowLiveTests):
    def test_deployment_uses_saved_selection_and_exact_unique_id(self):
        row=self.call(self.base,{'provider':'aws'})
        row=self.call(self.base+'/'+row['id'],{'base_revision':row['revision'],'config':{'regions':['eu-north-1'],'resources':['IAM','S3']},'schedule_enabled':False},'PATCH')
        with patch.dict(os.environ,COMPLIAID_AWS_PRINCIPAL_ARN='arn:aws:iam::123456789012:role/Collector'):
            deployment=self.call(self.base+'/'+row['id']+'/deployment',method='GET')
        self.assertEqual(deployment['permissions'],aws.policy_for(['IAM','S3'])['Statement'][0]['Action'])
        self.assertEqual(deployment['external_id'],row['external_id'])
        self.assertEqual(row['status'],'draft');self.assertFalse(row['schedule_enabled'])

    def test_external_id_cannot_be_replaced_by_client(self):
        row=self.call(self.base,{'provider':'aws'})
        self.call(self.base+'/'+row['id'],{'base_revision':row['revision'],'external_id':'chosen-by-client'},'PATCH',400)
        other=self.call(self.base,{'provider':'aws'})
        self.assertNotEqual(row['external_id'],other['external_id'])

    def test_unverified_draft_cannot_enqueue_collection(self):
        row=self.call(self.base,{'provider':'aws'})
        self.call(self.base+'/'+row['id']+'/runs',status=409)

def load_tests(loader,tests,pattern):
    import unittest
    return unittest.TestSuite(cls(name) for cls in (AWS01PolicyTests,AWS01CoverageTests,AWS01IntegrationTests)
                              for name in cls.__dict__ if name.startswith('test_'))
