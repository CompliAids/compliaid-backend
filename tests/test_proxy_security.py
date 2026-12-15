"""Trusted-peer boundaries, real session/CSRF APIs and fail-closed production startup."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings

from backend import models
from backend.proxy import TrustedProxyMiddleware


@override_settings(TRUSTED_PROXY_ENABLED=True, TRUSTED_PROXY_NETWORKS=('10.0.0.5/32','10.0.0.6/32','2001:db8:1::5/128'))
class ProxyBoundaryTests(SimpleTestCase):
    def request(self, peer='10.0.0.5', chain='198.51.100.8', proto='https'):
        return RequestFactory().get('/v1/auth/csrf',REMOTE_ADDR=peer, HTTP_X_FORWARDED_FOR=chain,
                                    HTTP_X_FORWARDED_PROTO=proto, HTTP_X_FORWARDED_HOST='attacker.invalid',
                                    HTTP_FORWARDED='for=attacker;proto=https')

    def apply(self, request):
        return TrustedProxyMiddleware(lambda r:HttpResponse('OK'))(request)

    def test_rightmost_untrusted_hop_wins_over_attacker_prefix(self):
        request=self.request(chain='192.0.2.99, 198.51.100.8, 10.0.0.6')
        self.assertEqual(self.apply(request).status_code,200)
        self.assertEqual(request.client_ip,'198.51.100.8')
        self.assertEqual(request.META['REMOTE_ADDR'],'10.0.0.5')
        self.assertTrue(request.trusted_proxy)
        self.assertEqual(request.META['HTTP_X_FORWARDED_PROTO'],'https')
        for key in ('HTTP_X_FORWARDED_FOR','HTTP_X_FORWARDED_HOST','HTTP_FORWARDED'):
            self.assertNotIn(key,request.META)

    def test_untrusted_sender_cannot_supply_client_ip_or_scheme(self):
        request=self.request(peer='198.51.100.20')
        self.assertEqual(self.apply(request).status_code,200)
        self.assertEqual(request.client_ip,'198.51.100.20')
        self.assertNotIn('HTTP_X_FORWARDED_PROTO',request.META)
        self.assertFalse(request.trusted_proxy)

    @override_settings(TRUSTED_PROXY_ENABLED=False,TRUSTED_PROXY_NETWORKS=())
    def test_disabled_mode_ignores_all_forwarded_metadata(self):
        request=self.request()
        self.apply(request)
        self.assertEqual(request.client_ip,'10.0.0.5')
        self.assertNotIn('HTTP_X_FORWARDED_PROTO',request.META)

    def test_trusted_peer_requires_valid_bounded_unambiguous_metadata(self):
        for chain in ('','garbage','198.51.100.8,','10.0.0.6',','.join(['198.51.100.8']*33),'X'*4097):
            with self.subTest(chain=chain[:35]):
                self.assertEqual(self.apply(self.request(chain=chain)).status_code,400)
        for proto in ('','https,http','https, https','ftp','HTTPS'):
            with self.subTest(proto=proto):
                self.assertEqual(self.apply(self.request(proto=proto)).status_code,400)

    def test_ipv6_and_ipv4_mapped_addresses_are_canonicalised(self):
        request=self.request(peer='2001:db8:1::5',chain='2001:db8:2::8')
        self.assertEqual(self.apply(request).status_code,200)
        self.assertEqual(request.client_ip,'2001:db8:2::8')
        request=self.request(peer='::ffff:10.0.0.5',chain='::ffff:198.51.100.8')
        self.apply(request)
        self.assertEqual(request.client_ip,'198.51.100.8')


@override_settings(LOCAL_DEV=False,SECURITY_PRODUCTION=True,SECURE_SSL_REDIRECT=True,
    TRUSTED_PROXY_ENABLED=True,TRUSTED_PROXY_NETWORKS=('10.0.0.5/32',),
    SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO','https'),
    ALLOWED_HOSTS=['api.example.com','localhost'],CSRF_TRUSTED_ORIGINS=['https://app.example.com'],
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class ProxyApiTests(TestCase):
    password='Fictional-Proxy-Test-Password-937!'

    def setUp(self):
        self.user=get_user_model().objects.create_user(username='owner@example.com',email='owner@example.com',password=self.password)
        models.AccountProfile.objects.create(user=self.user,email_verified=True)

    def client_for(self, ip='198.51.100.8', peer='10.0.0.5', **extra):
        return Client(enforce_csrf_checks=True,HTTP_HOST='api.example.com',REMOTE_ADDR=peer,
                      HTTP_X_FORWARDED_FOR=ip,HTTP_X_FORWARDED_PROTO='https',**extra)

    def post(self, client, path, data, origin='https://api.example.com', token=True):
        headers={'HTTP_ORIGIN':origin}
        if token: headers['HTTP_X_CSRFTOKEN']=client.get('/v1/auth/csrf').json()['csrfToken']
        return client.post(path,data=json.dumps(data),content_type='application/json',**headers)

    def test_https_proxy_allows_real_csrf_protected_signup_and_login(self):
        client=self.client_for()
        response=self.post(client,'/v1/auth/signup',dict(email='new@example.com',name='Fictional',password=self.password))
        self.assertEqual(response.status_code,200,response.content)
        self.assertEqual(self.post(client,'/v1/auth/login',dict(email=self.user.email,password=self.password)).status_code,200)

    def test_explicit_browser_origin_is_allowed_but_other_origins_and_missing_token_are_not(self):
        data=dict(email=self.user.email,password=self.password)
        self.assertEqual(self.post(self.client_for(),'/v1/auth/login',data,origin='https://app.example.com').status_code,200)
        self.assertEqual(self.post(self.client_for(),'/v1/auth/login',data,origin='https://evil.example.com').status_code,403)
        self.assertEqual(self.post(self.client_for(),'/v1/auth/login',data,token=False).status_code,403)

    def test_untrusted_forwarded_https_cannot_suppress_redirect(self):
        response=self.client_for(peer='198.51.100.8').get('/v1/auth/csrf')
        self.assertEqual(response.status_code,301)
        self.assertEqual(response['Location'],'https://api.example.com/v1/auth/csrf')
        response=self.client_for().get('/v1/auth/csrf',HTTP_X_FORWARDED_PROTO='http')
        self.assertEqual(response.status_code,301)

    @override_settings(SECURITY_API_LIMITS={'auth':(3,900)})
    def test_auth_quota_is_per_forwarded_client_not_shared_proxy(self):
        attacker=self.client_for(); victim=self.client_for(ip='198.51.100.9')
        for i in range(3):
            self.assertEqual(self.post(attacker,'/v1/auth/login',dict(email=f'wrong{i}@example.com',password='wrong')).status_code,401)
        self.assertEqual(self.post(attacker,'/v1/auth/login',dict(email='wrong4@example.com',password='wrong')).status_code,429)
        self.assertEqual(self.post(victim,'/v1/auth/login',dict(email=self.user.email,password=self.password)).status_code,200)

    @override_settings(SECURITY_API_LIMITS={'auth':(100,900)})
    def test_signup_throttle_is_per_forwarded_client(self):
        attacker=self.client_for()
        for n in range(20):
            self.assertEqual(self.post(attacker,'/v1/auth/signup',dict(email=f'fictional{n}@example.com',
                name='Fictional',password=self.password)).status_code,200)
        body=dict(email='new@example.com',name='Fictional',password=self.password)
        self.assertEqual(self.post(attacker,'/v1/auth/signup',body).status_code,429)
        self.assertEqual(self.post(self.client_for(ip='198.51.100.9'),'/v1/auth/signup',body).status_code,200)

    @override_settings(SECURE_SSL_REDIRECT=False,SECURITY_API_LIMITS={'auth':(2,900)})
    def test_untrusted_xff_changes_do_not_evade_auth_quota(self):
        client=self.client_for(peer='198.51.100.20')
        for n in range(3):
            token=client.get('/v1/auth/csrf').json()['csrfToken']
            response=client.post('/v1/auth/login',data=json.dumps(dict(email=f'wrong{n}@example.com',password='wrong')),
                content_type='application/json',HTTP_X_CSRFTOKEN=token,HTTP_X_FORWARDED_FOR=f'192.0.2.{n}')
            self.assertEqual(response.status_code,401 if n<2 else 429)

    @override_settings(LOCAL_DEV=True,SECURITY_PRODUCTION=False)
    def test_trusted_local_proxy_cannot_enter_anonymous_dev_workspace(self):
        with override_settings(TRUSTED_PROXY_NETWORKS=('127.0.0.1/32',)):
            client=self.client_for(peer='127.0.0.1')
            response=client.get('/v1/assessments',HTTP_HOST='localhost')
            self.assertEqual(response.status_code,401)


class ProductionStartupTests(SimpleTestCase):
    def startup(self, module='config.settings', **values):
        env=os.environ.copy()
        for key in ('COMPLIANCE_PROXY_ENABLED','COMPLIANCE_TRUSTED_PROXIES','DJANGO_CSRF_TRUSTED_ORIGINS'):
            env.pop(key,None)
        env.update(COMPLIANCE_ENV='production',COMPLIANCE_AUTH_REQUIRED='1',
                   DJANGO_SECRET_KEY='fictional-startup-secret-1234567890-ABCDEFGHIJKLMNOPQRSTUVWXYZ',
                   MFA_ENCRYPTION_KEY=Fernet.generate_key().decode())
        env.update(values)
        return subprocess.run([sys.executable,'-c',f'import {module}; print("settings-loaded")'],
            cwd=Path(__file__).resolve().parents[1],env=env,capture_output=True,text=True,timeout=20)

    def test_production_missing_or_invalid_mfa_key_fails_before_serving(self):
        for key in ('','invalid-key','x'*44):
            result=self.startup(MFA_ENCRYPTION_KEY=key)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Set a valid MFA_ENCRYPTION_KEY for production.',result.stderr)
            if key: self.assertNotIn(key,result.stderr)

    def test_valid_production_key_and_direct_tls_configuration_start(self):
        result=self.startup()
        self.assertEqual(result.returncode,0,result.stderr)

    def test_wsgi_and_asgi_entrypoints_reject_missing_production_key(self):
        for module in ('config.wsgi','config.asgi'):
            with self.subTest(module=module):
                result=self.startup(module=module,MFA_ENCRYPTION_KEY='')
                self.assertNotEqual(result.returncode,0)
                self.assertIn('Set a valid MFA_ENCRYPTION_KEY for production.',result.stderr)

    def test_valid_explicit_proxy_and_browser_origins_start(self):
        result=self.startup(COMPLIANCE_PROXY_ENABLED='1',COMPLIANCE_TRUSTED_PROXIES='10.0.0.5,2001:db8:1::/64',
                            DJANGO_CSRF_TRUSTED_ORIGINS='https://app.example.com,https://admin.example.com:8443')
        self.assertEqual(result.returncode,0,result.stderr)

    def test_invalid_or_unbounded_proxy_configuration_fails_closed(self):
        for values in [dict(COMPLIANCE_PROXY_ENABLED='1'),dict(COMPLIANCE_PROXY_ENABLED='yes'),
                       dict(COMPLIANCE_TRUSTED_PROXIES='10.0.0.5'),
                       *[dict(COMPLIANCE_PROXY_ENABLED='1',COMPLIANCE_TRUSTED_PROXIES=network)
                         for network in ('0.0.0.0/0','::/0','not-a-network','10.0.0.5/24')]]:
            with self.subTest(values=values): self.assertNotEqual(self.startup(**values).returncode,0)

    def test_invalid_production_csrf_origins_fail_closed(self):
        for origin in ('*','http://app.example.com','https://app.example.com/path','https://user:pass@app.example.com',
                       'https://app.example.com?query=1','https://app.example.com:99999'):
            with self.subTest(origin=origin):
                self.assertNotEqual(self.startup(DJANGO_CSRF_TRUSTED_ORIGINS=origin).returncode,0)

    @override_settings(TRUSTED_PROXY_ENABLED=True,TRUSTED_PROXY_NETWORKS=('10.0.0.5/32',),
                       SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO','https'))
    def test_configuration_checker_rejects_proxy_middleware_in_wrong_order(self):
        output=io.StringIO()
        with override_settings(MIDDLEWARE=['django.middleware.security.SecurityMiddleware','backend.proxy.TrustedProxyMiddleware',
                                          'backend.security_middleware.SecurityMiddleware','backend.middleware.WorkspaceMiddleware']):
            with self.assertRaises(CommandError): call_command('check_security_config',stdout=output)
        self.assertIn('trusted_proxy_configuration_invalid',output.getvalue())
