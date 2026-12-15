"""Retired credentials cannot regain authority through headers, flags, CLIs or rollback data."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings

from backend import models, service
from .security_support import login


@override_settings(LOCAL_DEV=True)
class SessionOnlyAccessTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create(username='owner@example.com',email='owner@example.com')
        self.other=get_user_model().objects.create(username='other@example.com',email='other@example.com')
        for user in (self.user,self.other): models.AccountProfile.objects.create(user=user,email_verified=True)
        self.workspace=models.Workspace.objects.create(name='Fictional owner workspace',created_by=self.user)
        self.foreign=models.Workspace.objects.create(name='Fictional other workspace',created_by=self.other)
        self.member=models.Membership.objects.create(workspace=self.workspace,user=self.user,role='owner')
        models.Membership.objects.create(workspace=self.foreign,user=self.other,role='owner')
        self.case=models.Assessment.objects.create(id='fictional-case',workspace=str(self.workspace.pk),entity='Fictional',
            application='Test',environment='test',start='2026-01-01',end='2026-03-31',control='C08')

    def client_for(self, signed=False, **extra):
        client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost',**extra)
        if signed: login(client,self.user)
        return client

    def test_loopback_and_development_flags_never_grant_anonymous_reviewer(self):
        for peer in ('127.0.0.1','::1','198.51.100.7'):
            client=self.client_for(REMOTE_ADDR=peer)
            for method,path in [('GET','/v1/assessments'),('POST','/v1/organisations')]:
                with self.subTest(peer=peer,method=method):
                    response=client.generic(method,path,data='{}',content_type='application/json')
                    self.assertEqual(response.status_code,401)
                    self.assertEqual(response.json(),{'error':'Login required'})
        self.assertFalse(models.Organisation.objects.exists())

    def test_stale_cookie_and_forged_forwarding_do_not_enter_dev_workspace(self):
        client=self.client_for(); client.cookies['sessionid']='not-a-valid-session'
        response=client.get('/v1/assessments',HTTP_ORIGIN='http://localhost',HTTP_X_FORWARDED_FOR='127.0.0.1',
            HTTP_X_FORWARDED_PROTO='http',HTTP_FORWARDED='for=127.0.0.1',HTTP_SEC_FETCH_SITE='same-origin')
        self.assertEqual(response.status_code,401)

    def test_bearer_headers_are_rejected_in_all_modes_even_with_a_valid_session(self):
        for production in (False,True):
            for signed in (False,True):
                for header in ('Bearer retired','bearer retired','BEARER retired','  Bearer\tretired','Bearer'):
                    with self.subTest(production=production,signed=signed,header=header), override_settings(SECURITY_PRODUCTION=production):
                        response=self.client_for(signed).get('/v1/assessments',HTTP_AUTHORIZATION=header,
                            HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
                        self.assertEqual(response.status_code,401)
                        self.assertNotIn('retired',response.content.decode())

    def test_verified_sessions_require_explicit_live_workspace_membership(self):
        client=self.client_for(True)
        self.assertEqual(client.get('/v1/assessments').status_code,400)
        own=client.get('/v1/assessments',HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(own.status_code,200)
        self.assertEqual([row['id'] for row in own.json()],['fictional-case'])
        self.assertEqual(client.get('/v1/assessments',HTTP_X_WORKSPACE_ID=str(self.foreign.pk)).status_code,404)
        self.member.active=False;self.member.save()
        self.assertEqual(client.get('/v1/assessments',HTTP_X_WORKSPACE_ID=str(self.workspace.pk)).status_code,404)

    def test_unverified_session_cannot_fall_back_to_local_reviewer(self):
        client=self.client_for(True)
        models.AccountProfile.objects.filter(user=self.user).update(email_verified=False)
        self.assertEqual(client.get('/v1/assessments',HTTP_X_WORKSPACE_ID=str(self.workspace.pk)).status_code,403)

    def test_csrf_and_native_role_checks_remain_required_in_development(self):
        client=self.client_for(True); headers={'HTTP_X_WORKSPACE_ID':str(self.workspace.pk)}
        response=client.post('/v1/organisations',data='{}',content_type='application/json',**headers)
        self.assertEqual(response.status_code,403)
        token=client.get('/v1/auth/csrf').json()['csrfToken']
        self.member.role='viewer';self.member.save()
        self.assertEqual(client.post('/v1/organisations',data='{}',content_type='application/json',
            HTTP_X_CSRFTOKEN=token,**headers).status_code,403)
        self.member.role='contributor';self.member.save()
        self.assertEqual(client.put('/v1/assessments/fictional-case/facts',data='{}',content_type='application/json',
            HTTP_X_CSRFTOKEN=token,**headers).status_code,403)

    def test_auth_bootstrap_is_public_without_granting_a_workspace(self):
        client=self.client_for()
        self.assertEqual(client.get('/v1/auth/csrf').status_code,200)
        self.assertEqual(client.get('/v1/auth/me').status_code,401)
        self.assertEqual(client.get('/v1/assessments',HTTP_X_WORKSPACE_ID=str(self.workspace.pk)).status_code,401)

    def test_no_runtime_model_table_or_issuer_remains(self):
        with self.assertRaises(LookupError): apps.get_model('backend','WorkspaceToken')
        self.assertNotIn('token',connection.introspection.table_names())
        self.assertFalse(hasattr(service,'issue'))


class RetiredConfigurationTests(SimpleTestCase):
    def test_old_access_flags_fail_closed_for_development_and_production(self):
        for mode in ('development','production'):
            for changes in ({'COMPLIANCE_AUTH_REQUIRED':'0'},{'COMPLIANCE_AUTH_REQUIRED':'false'},
                            {'COMPLIANCE_REQUIRE_TOKEN':'0'},{'COMPLIANCE_REQUIRE_TOKEN':'1'}):
                env=os.environ.copy()
                for key in ('COMPLIANCE_REQUIRE_TOKEN','COMPLIANCE_PROXY_ENABLED','COMPLIANCE_TRUSTED_PROXIES','DJANGO_CSRF_TRUSTED_ORIGINS'):
                    env.pop(key,None)
                env.update(COMPLIANCE_ENV=mode,COMPLIANCE_AUTH_REQUIRED='1',
                    DJANGO_SECRET_KEY='fictional-settings-only-1234567890-ABCDEFGHIJKLMNOPQRSTUVWXYZ',
                    MFA_ENCRYPTION_KEY=Fernet.generate_key().decode())
                env.update(changes)
                result=subprocess.run([sys.executable,'-c','import config.settings'],env=env,
                    cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=20)
                with self.subTest(mode=mode,changes=changes):
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('authenticated account sessions',result.stderr)

    def test_grant_and_revoke_commands_no_longer_exist(self):
        for action in ('grant','revoke'):
            with self.subTest(action=action), self.assertRaises(CommandError):
                call_command('library',action,'workspace','actor',stdout=io.StringIO(),stderr=io.StringIO())

    def test_compatibility_cli_rejects_removed_options_before_migration(self):
        from backend.__main__ import main
        for arguments in (['grant','workspace','actor','reviewer'],['revoke','workspace','actor'],['serve','--require-token']):
            with self.subTest(arguments=arguments), patch.object(sys,'argv',['backend',*arguments]), patch('subprocess.run') as run:
                with self.assertRaises(SystemExit) as denied: main()
                self.assertEqual(denied.exception.code,2)
                run.assert_not_called()


class TokenRetirementMigrationTests(TransactionTestCase):
    def test_migration_deletes_credentials_and_preserves_business_records(self):
        before=[('backend','0025_collector_bundles')]; after=[('backend','0026_remove_legacy_workspace_tokens')]
        executor=MigrationExecutor(connection)
        try:
            executor.migrate(before)
            old=executor.loader.project_state(before).apps
            old.get_model('backend','WorkspaceToken').objects.create(digest='fictional-obsolete-digest',
                workspace='legacy-workspace',actor='legacy-reviewer',role='reviewer')
            organisation=old.get_model('backend','Organisation').objects.create(workspace='legacy-workspace',created_by='historical-actor')
            identity=organisation.pk
            MigrationExecutor(connection).migrate(after)
            self.assertNotIn('token',connection.introspection.table_names())
            self.assertTrue(models.Organisation.objects.filter(pk=identity,workspace='legacy-workspace',created_by='historical-actor').exists())
        finally:
            MigrationExecutor(connection).migrate(after)
