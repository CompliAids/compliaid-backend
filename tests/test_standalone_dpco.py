"""Standalone identity boundaries; fictional accounts and CSRF-checked API requests."""
import json
from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from backend import models as m, service, security, delegation
from .security_support import login


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class StandaloneDPCOTests(TestCase):
    password='Fictional-Strong-Password-482!'

    def setUp(self):
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost')

    def call(self,path,body=None,method='POST',status=200,client=None,**headers):
        client=client or self.client
        if method!='GET': headers['HTTP_X_CSRFTOKEN']=client.get('/v1/auth/csrf').json()['csrfToken']
        with self.captureOnCommitCallbacks(execute=True):
            r=client.generic(method,path,json.dumps(body or {}),content_type='application/json',**headers)
        self.assertEqual(r.status_code,status,r.content)
        return r.json()

    def user(self,address,kind='organisation'):
        user=get_user_model().objects.create_user(username=address,email=address,password=self.password)
        m.AccountProfile.objects.create(user=user,email_verified=True,account_type=kind)
        return user

    def external(self):
        user=self.user('standalone@example.test','external_dpco')
        m.MFADevice.objects.create(user=user,enabled=True,revision=1,encrypted_secret=security.encrypt('JBSWY3DPEHPK3PXP'))
        login(self.client,user);return user

    def company(self):
        user=self.user('company@example.test');workspace=m.Workspace.objects.create(name='Fictional customer',created_by=user)
        m.Membership.objects.create(workspace=workspace,user=user,role='owner')
        client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(client,user)
        return user,workspace,client

    def test_standalone_signup_verification_login_creates_no_company(self):
        body=dict(name='Fictional DPCO',email='DPCO@example.test',password=self.password)
        response=self.call('/v1/auth/dpco/signup',body)
        self.assertEqual(set(response),{'message'})
        user=get_user_model().objects.get(username='dpco@example.test')
        self.assertEqual(user.accountprofile.account_type,'external_dpco')
        self.assertFalse(m.Workspace.objects.exists());self.assertFalse(m.Membership.objects.exists())
        code=mail.outbox[-1].body.splitlines()[-1]
        self.call('/v1/auth/verify-email',{'code':code})
        data=self.call('/v1/auth/login',dict(email=user.email,password=self.password))
        self.assertEqual(data['account_type'],'external_dpco');self.assertTrue(data['email_verified'])
        self.assertEqual(self.call('/v1/auth/me',method='GET')['account_type'],'external_dpco')

    def test_signup_does_not_reclassify_existing_accounts_or_enumerate_email(self):
        user=self.user('company@example.test')
        known=self.call('/v1/auth/dpco/signup',dict(name='DPCO',email=user.email,password=self.password))
        unknown=self.call('/v1/auth/dpco/signup',dict(name='DPCO',email='new@example.test',password=self.password))
        self.assertEqual(known,unknown);user.accountprofile.refresh_from_db()
        self.assertEqual(user.accountprofile.account_type,'organisation')
        self.call('/v1/auth/signup',dict(name='Company',email='new@example.test',password=self.password,account_type='organisation'))
        self.assertEqual(m.AccountProfile.objects.get(user__email='new@example.test').account_type,'external_dpco')

    def test_external_account_cannot_create_list_or_join_native_workspaces(self):
        external=self.external();owner,workspace,_=self.company()
        self.call('/v1/workspaces',{'name':'Forbidden'},status=403)
        self.call('/v1/workspaces',method='GET',status=403)
        code='fictional-native-invitation'
        invitation=m.WorkspaceInvitation.objects.create(workspace=workspace,email=external.email,role='reviewer',digest=service.digest(code.encode()),invited_by=owner,expires_at=timezone.now()+timedelta(days=1))
        self.call('/v1/workspace-invitations/accept',{'code':code},status=403)
        invitation.refresh_from_db();self.assertIsNone(invitation.accepted_at)
        self.assertFalse(m.Membership.objects.filter(user=external).exists())

    def test_even_an_erroneous_membership_cannot_enable_native_access(self):
        external=self.external();_,workspace,owner_client=self.company()
        row=m.Membership.objects.create(workspace=workspace,user=external,role='reviewer',active=False)
        self.call(f'/v1/workspaces/{workspace.pk}/members/{external.pk}',{'active':True},method='PATCH',client=owner_client,status=403)
        row.refresh_from_db();self.assertFalse(row.active)
        row.active=True;row.save(update_fields=['active'])
        self.call(f'/v1/workspaces/{workspace.pk}',method='GET',status=403)
        self.call('/v1/assessments',method='GET',status=403,HTTP_X_WORKSPACE_ID=str(workspace.pk))

    def test_external_account_cannot_receive_general_partner_scope(self):
        external=self.external();_,workspace,client=self.company()
        self.call(f'/v1/workspaces/{workspace.pk}/access-grants',dict(grantee_user_id=external.pk),client=client,status=400)
        self.assertFalse(m.AccessGrant.objects.exists())

    def test_legacy_generic_grants_cannot_be_discovered_accepted_or_used(self):
        external=self.external();owner,workspace,_=self.company()
        grant=m.AccessGrant.objects.create(workspace=workspace,grantee=external,kind='partner',status='offered',
            permissions=['assessments.read'],scope={'workspace':True},starts_at=timezone.now()-timedelta(minutes=1),
            expires_at=timezone.now()+timedelta(hours=1),created_by=owner,approved_by=owner,reason='Legacy general grant',reference='Fictional')
        self.assertEqual(self.call('/v1/access-grants',method='GET')['grants'],[])
        self.call(f'/v1/access-grants/{grant.pk}',method='GET',status=404)
        data=self.call(f'/v1/access-grants/{grant.pk}/accept',{'base_revision':1},status=403)
        self.assertIn('report engagement invitation',data['error'])
        grant.refresh_from_db();self.assertEqual(grant.status,'offered')
        grant.status='active';grant.save(update_fields=['status'])
        with self.assertRaisesMessage(PermissionError,'report engagement invitation'):
            delegation.live(grant.pk,external)

    def test_enrolment_rejects_company_history_uninvited_users_and_non_boolean_ack(self):
        user=self.user('legacy@example.test');login(self.client,user)
        self.call('/v1/auth/dpco/enrol',{'accepted':1},status=400)
        self.call('/v1/auth/dpco/enrol',{'accepted':True},status=403)
        _,workspace,_=self.company();m.Membership.objects.create(workspace=workspace,user=user,role='viewer',active=False)
        self.call('/v1/auth/dpco/enrol',{'accepted':True},status=403)
        user.accountprofile.refresh_from_db();self.assertEqual(user.accountprofile.account_type,'organisation')

    def test_registration_and_enrolment_require_csrf_and_authentication(self):
        r=self.client.post('/v1/auth/dpco/signup',json.dumps(dict(name='DPCO',email='x@example.test',password=self.password)),content_type='application/json')
        self.assertEqual(r.status_code,403)
        self.call('/v1/auth/dpco/enrol',{'accepted':True},status=401)

    def test_existing_member_is_not_automatically_reclassified(self):
        user,_,_=self.company()
        migration=import_module('backend.migrations.0038_standalone_dpco_accounts')
        migration.classify_existing_reviewers(apps,SimpleNamespace(connection=SimpleNamespace(alias='default')))
        user.accountprofile.refresh_from_db();self.assertEqual(user.accountprofile.account_type,'organisation')
