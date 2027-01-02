"""C08 backend regression with the actual bridge in its model-off state."""
import secrets
import threading
from http.server import HTTPServer

from django.test import override_settings

from backend import models
from scripts.lfm3_service import Handler
from tests import test_shared_compliance as fixtures


class OfflineAssessmentTests(fixtures.SharedComplianceTests):
    def test_c08_assessment_survives_unready_lfm3(self):
        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            token = secrets.token_urlsafe(48)
            server.auth = ("Bearer " + token).encode()
            server.provider = None
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with override_settings(ANALYST_PROVIDER="lfm3", ANALYST_ENABLED=True,
                                       LFM3_PORT=server.server_port, LFM3_SECRET=token):
                    case = self.case("C08", environment="test")
                    self.upload(case, self.rows)
                    path = f"/assessments/{case}/analyst"
                    bundle = self.call(path+"/retrieval", {"mode":"facts","question":"Is review documented?"}, "POST")
                    self.call(path+"/runs/jobs", bundle, "POST", status=503)
                    self.assertFalse(models.AnalystRun.objects.exists())
                    self.assertFalse(models.AnalystArtifact.objects.exists())
                    result = self.assess(case)
                    self.assertTrue(result["run_id"])
            finally:
                server.shutdown()
                thread.join()



def load_tests(loader, tests, pattern):
    import unittest
    return unittest.TestSuite([OfflineAssessmentTests("test_c08_assessment_survives_unready_lfm3")])
