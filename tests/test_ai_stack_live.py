"""Explicit, fictional real-inference test; no provider or HTTP-response mocks."""
import json
import os
from pathlib import Path
import time
import unittest
from django.test import override_settings
from backend import analyst_provider, jobs, models
from . import test_shared_compliance as fixtures


@unittest.skipUnless(os.environ.get("RUN_AI_STACK_LIVE")=="1", "Explicit real AI stack opt-in required")
class AIStackLiveTests(fixtures.SharedComplianceTests):
    def test_real_provider_through_backend_job(self):
        root=Path(__file__).resolve().parents[1]
        config=json.loads((root/"var/ai-stack.local.json").read_text())
        with override_settings(ANALYST_ENABLED=True,ANALYST_PROVIDER="lfm3",LFM3_PORT=config["LFM3_PORT"],
                               LFM3_SECRET=config["LFM3_SECRET"],ANALYST_TIMEOUT_SECONDS=int(config["ANALYST_TIMEOUT_SECONDS"])):
            identity=analyst_provider.identity()
            case=self.case("C08",environment="test")
            self.call(f"/assessments/{case}/evidence?filename=fictional.txt",
                      b"FICTIONAL. No access review record is supplied. No reviewer or completed review is documented.","POST")
            base=f"/assessments/{case}/analyst"
            self.assertTrue(self.call(base+"/status")["available"])
            bundle=self.call(base+"/retrieval",dict(mode="facts",question="Who completed the access review?"),"POST")
            job=self.call(base+"/runs/jobs",bundle,"POST",status=202)
            started=time.monotonic()
            outcome=jobs.perform_one("real-ai-stack",str(self.workspace.pk),lease_seconds=600)
            current=self.call("/jobs/"+job["id"])
            run=models.AnalystRun.objects.get(job_id=job["id"])
            detail=self.call(base+"/runs/"+str(run.pk))
            receipt=dict(real_inference=True,provider=identity,job_status=outcome,error_code=current["error_code"],
                         seconds=round(time.monotonic()-started,2),review_status=detail["review_status"],
                         output=detail.get("output"),suggestion_only=detail["suggestion_only"])
            (root/"var/ai-stack-real-inference.json").write_text(json.dumps(receipt,indent=2))
            self.assertEqual(outcome,"succeeded",current)
            self.assertEqual(detail["review_status"],"awaiting_review")
            self.assertEqual(detail["output"]["output"]["claims"],[])
            self.assertTrue(detail["output"]["output"]["abstention"])


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([AIStackLiveTests("test_real_provider_through_backend_job")])
