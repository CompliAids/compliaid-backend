import json
import secrets
import threading
from http.server import HTTPServer
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings
from backend import analyst_provider as client
from scripts import lfm3_service as bridge


@override_settings(ANALYST_PROVIDER="lfm3", ANALYST_ENABLED=True)
class LocalProviderTests(SimpleTestCase):
    def setUp(self):
        server = HTTPServer(("127.0.0.1", 0), bridge.Handler)
        self.addCleanup(server.server_close)
        token = secrets.token_hex(32)
        server.auth = ("Bearer " + token).encode()
        server.provider = Mock(fatal=None)
        server.provider.identity.return_value = client.LFM3_PIN.copy()
        server.provider.generate.return_value = ({"claims": [], "abstention": "Insufficient evidence"}, {})
        server.tokens = lambda *_: [1] * 25
        server.context, server.output = 1024, 320
        self.server = server
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.enterContext(override_settings(LFM3_SECRET=token, LFM3_PORT=server.server_port))

    def test_bridge_roundtrip(self):
        expected = client.identity()
        output, _ = client.generate([], {}, expected)
        self.assertEqual(output["claims"], [])
        self.server.provider.generate.assert_called_once_with([], {}, expected)

    def test_changed_identity(self):
        self.server.provider.identity.return_value["digest"] = "wrong"
        with self.assertRaises(client.Unavailable):
            client.identity()

    def test_authentication(self):
        with override_settings(LFM3_SECRET="x"*32), self.assertRaises(client.Unavailable):
            client.identity()

    def test_timeout_and_invalid_native_json(self):
        for error, expected in [(TimeoutError(), client.Unavailable),
                                (json.JSONDecodeError("invalid", "", 0), client.InvalidOutput)]:
            self.server.provider.generate.side_effect = error
            with self.assertRaises(expected):
                client.generate([], {}, client.identity())

    def test_native_deadline_is_reported_as_generation_timeout(self):
        self.server.provider.generate.side_effect = TimeoutError("deadline")
        with self.assertRaises(client.GenerationTimeout):
            client.generate([], {}, client.identity())

    def test_offline_and_no_fallback(self):
        self.server.provider = None
        with patch.object(client, "ollama_identity") as fallback, self.assertRaises(client.Unavailable):
            client.identity()
        fallback.assert_not_called()

    def test_disabled_selection(self):
        with override_settings(ANALYST_PROVIDER="disabled"), patch.object(client, "lfm3_request") as transport:
            with self.assertRaises(client.Unavailable):
                client.identity()
            transport.assert_not_called()

    def test_missing_package(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as root, patch.dict("os.environ", LFM3_RUNTIME=root):
            with self.assertRaises(FileNotFoundError):
                bridge.load_provider()

    def test_status_override_cannot_pass_existing_grounding(self):
        from backend import analyst_grounding
        self.server.provider.generate.return_value = ({"claims": [], "abstention": "none",
                                                       "compliance_status": "fully_satisfied"}, {})
        output, _ = client.generate([], {}, client.identity())
        with self.assertRaises(client.InvalidOutput):
            analyst_grounding.resolve(output, {"sources": []})

    def test_native_budget_rejection_precedes_inference(self):
        self.server.output = 64
        with self.assertRaises(client.InvalidOutput):
            client.generate([], {}, client.identity())
        self.server.provider.generate.assert_not_called()
