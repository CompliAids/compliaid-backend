"""Local AWS bootstrap checks do not contact AWS or save credentials."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock,patch
from django.test import SimpleTestCase
from scripts import configure_local_aws as setup

class LocalAWSSetupTests(SimpleTestCase):
 def test_role_session_matching_is_exact(self):
  role="arn:aws:iam::123456789012:role/team/CompliAidCollector"
  self.assertTrue(setup.matches_role("arn:aws:sts::123456789012:assumed-role/CompliAidCollector/local",role))
  for caller in ["arn:aws:sts::999999999999:assumed-role/CompliAidCollector/local","arn:aws:sts::123456789012:assumed-role/CompliAidCollectorExtra/local",None]:
   self.assertFalse(setup.matches_role(caller,role))

 def test_wrong_identity_is_not_saved(self):
  client=Mock();client.get_caller_identity.return_value={"Arn":"arn:aws:iam::123456789012:user/Administrator"}
  session=Mock();session.client.return_value=client
  with self.assertRaises(ValueError):setup.configure("arn:aws:iam::123456789012:role/CompliAidCollector","fixture",write=True,session_factory=Mock(return_value=session))

 def test_invalid_input_does_not_contact_aws(self):
  factory=Mock()
  with self.assertRaises(ValueError):setup.configure("arn:aws:iam::123456789012:root","fixture",session_factory=factory)
  factory.assert_not_called()

 def test_save_contains_only_non_secret_settings_after_matching_identity(self):
  factory=Mock();factory.return_value.client.return_value.get_caller_identity.return_value={"Arn":"arn:aws:sts::123456789012:assumed-role/CompliAidCollector/local"}
  with TemporaryDirectory(dir=setup.ROOT/"var") as folder,patch.object(setup,"ROOT",Path(folder)):
   result=setup.configure("arn:aws:iam::123456789012:role/CompliAidCollector","fixture",write=True,session_factory=factory)
   config=json.loads((Path(folder)/"var"/"aws-connection.local.json").read_text(encoding="utf-8"))
   self.assertEqual(set(config),{"COMPLIAID_AWS_PRINCIPAL_ARN","AWS_PROFILE","AWS_DEFAULT_REGION"})
   self.assertTrue(result["identity_verified"]);self.assertFalse(result["credentials_saved"])

 def test_bootstrap_has_no_wildcard_customer_access(self):
  template=json.loads((setup.ROOT/"config"/"aws-collector-bootstrap.json").read_text(encoding="utf-8"))
  trust=template["Resources"]["CollectorRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]
  self.assertEqual(trust["Principal"],{"AWS":{"Ref":"OperatorPrincipalArn"}})
  policy=template["Resources"]["CustomerRoleAccess"]
  self.assertEqual(policy["Condition"],"HasCustomerRole")
  statement=policy["Properties"]["PolicyDocument"]["Statement"][0]
  self.assertEqual(statement["Action"],"sts:AssumeRole")
  self.assertEqual(statement["Resource"],{"Ref":"CustomerRoleArn"})
