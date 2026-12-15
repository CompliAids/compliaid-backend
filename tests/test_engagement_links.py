"""Invitation links are configured navigation destinations, not bearer credentials."""
from uuid import uuid4

from django.test import SimpleTestCase, override_settings

from backend import engagement_context, service


class EngagementLinkTests(SimpleTestCase):
    @override_settings(COMPLIANCE_FRONTEND_ORIGIN="https://review.example.test/", SECURITY_PRODUCTION=True)
    def test_configured_https_origin_and_exact_grant_navigation(self):
        gid = uuid4()
        self.assertEqual(engagement_context.invitation_url(gid), "https://review.example.test/dpco?engagement=" + str(gid))

    @override_settings(SECURITY_PRODUCTION=False)
    def test_only_loopback_http_is_allowed_in_development(self):
        for origin in ("http://127.0.0.1:3000", "http://localhost:3000", "http://[::1]:3000"):
            with self.subTest(origin=origin), override_settings(COMPLIANCE_FRONTEND_ORIGIN=origin):
                self.assertTrue(engagement_context.invitation_url(uuid4()).startswith(origin + "/dpco?engagement="))

    def test_credentials_paths_query_fragments_and_bad_schemes_fail_closed(self):
        for origin in ("", None, "//example.test", "http://example.test", "ftp://example.test",
                       "https://user:secret@example.test", "https://example.test/path", "https://example.test/?",
                       "https://example.test/#", "https://example.test/?redirect=other", "https://example.test\\other",
                       "https://example.test\n", "https://example.test:notaport"):
            with self.subTest(origin=origin), override_settings(COMPLIANCE_FRONTEND_ORIGIN=origin, SECURITY_PRODUCTION=False):
                with self.assertRaises(service.Conflict):
                    engagement_context.invitation_url(uuid4())

    @override_settings(COMPLIANCE_FRONTEND_ORIGIN="http://127.0.0.1:3000", SECURITY_PRODUCTION=True)
    def test_production_requires_https_even_for_loopback(self):
        with self.assertRaises(service.Conflict):
            engagement_context.invitation_url(uuid4())
