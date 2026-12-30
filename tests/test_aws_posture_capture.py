"""Customer-side AWS collection with fake SDK clients. No AWS credentials/network."""
from unittest.mock import Mock
from django.test import SimpleTestCase
from scripts import capture_aws_posture as capture
from backend.security_posture import evaluate


class AWSPostureCaptureTests(SimpleTestCase):
    def setUp(self):
        self.account = "123456789012"; self.region = "us-west-2"
        self.arn = f"arn:aws:cloudtrail:{self.region}:{self.account}:trail/fictional"
        self.kw = dict(account=self.account, region=self.region, trail_arn=self.arn, account_ref="test-account", trail_ref="test-trail")
        self.session = Mock(); self.sts = Mock(); self.s3 = Mock(); self.trail = Mock()
        self.session.client.side_effect = lambda name, **kwargs: {"sts": self.sts, "s3control": self.s3, "cloudtrail": self.trail}[name]
        self.sts.get_caller_identity.return_value = {"Account":self.account,"Arn":"not-for-output"}
        self.s3.get_public_access_block.return_value = {"PublicAccessBlockConfiguration":dict.fromkeys(capture.BPA_FIELDS,True)}
        self.trail.get_trail.return_value = {"Trail":{"TrailARN":self.arn,"HomeRegion":self.region,"IsMultiRegionTrail":True}}
        self.trail.get_trail_status.return_value = {"IsLogging":True}
        self.trail.get_event_selectors.return_value = {"TrailARN":self.arn,"EventSelectors":[{"IncludeManagementEvents":True,"ReadWriteType":"All","ExcludeManagementEventSources":[]}]}

    def test_selected_account_and_trail_read_only(self):
        result = capture.capture(self.session, **self.kw)
        self.assertEqual(evaluate(result)["counts"]["Passed"],2)
        self.s3.get_public_access_block.assert_called_once_with(AccountId=self.account)
        self.trail.get_trail.assert_called_once_with(Name=self.arn)
        self.trail.get_trail_status.assert_called_once_with(Name=self.arn)
        self.trail.get_event_selectors.assert_called_once_with(TrailName=self.arn)
        self.assertNotIn(self.account,str(result)); self.assertNotIn(self.arn,str(result))
        self.assertEqual(result["source_mode"],"uploaded")

    def test_wrong_account_and_trail_do_not_collect(self):
        self.sts.get_caller_identity.return_value = {"Account":"987654321098"}
        with self.assertRaises(capture.ScopeError): capture.capture(self.session, **self.kw)
        self.s3.get_public_access_block.assert_not_called(); self.trail.get_trail.assert_not_called()
        self.session.reset_mock()
        with self.assertRaises(capture.ScopeError): capture.capture(self.session, **{**self.kw,"trail_arn":self.arn.replace(self.account,"987654321098")})
        self.session.client.assert_not_called()

    def test_missing_and_advanced_selector_coverage_unknown(self):
        self.s3.get_public_access_block.return_value = {"PublicAccessBlockConfiguration":{"BlockPublicAcls":True}}
        self.trail.get_event_selectors.return_value = {"TrailARN":self.arn,"AdvancedEventSelectors":[{"Name":"advanced"}]}
        self.assertEqual(evaluate(capture.capture(self.session, **self.kw))["counts"]["Unknown"],2)

    def test_denied_and_failed_reads_are_not_passes(self):
        class Denied(Exception): response={"Error":{"Code":"AccessDenied"}}
        self.s3.get_public_access_block.side_effect = Denied("secret that should never appear")
        self.trail.get_trail_status.side_effect = RuntimeError("also secret")
        result = capture.capture(self.session, **self.kw)
        self.assertNotIn("secret",str(result))
        self.assertEqual(evaluate(result)["counts"]["Unavailable"],1)
        self.assertEqual(evaluate(result)["counts"]["Error"],1)

    def test_selector_union_and_exclusions(self):
        def selector(mode, excluded=None): return {"IncludeManagementEvents":True,"ReadWriteType":mode,"ExcludeManagementEventSources":excluded or []}
        self.assertEqual(capture.management_coverage({"EventSelectors":[selector("ReadOnly"),selector("WriteOnly")]}),(True,True))
        self.assertEqual(capture.management_coverage({"EventSelectors":[selector("ReadOnly")]}),(True,False))
        self.assertEqual(capture.management_coverage({"EventSelectors":[selector("All",["kms.amazonaws.com"])]}),(None,None))

    def test_unexpected_trail_response_never_queries_another_trail(self):
        self.trail.get_trail.return_value={"Trail":{"TrailARN":self.arn+"-different","HomeRegion":self.region}}
        result=capture.capture(self.session,**self.kw)
        self.trail.get_trail_status.assert_not_called(); self.trail.get_event_selectors.assert_not_called()
        self.assertEqual(evaluate(result)["counts"]["Unknown"],1)
