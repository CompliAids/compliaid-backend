"""Authenticated loopback bridge for the pinned experimental CPU provider."""
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer


def pinned(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise RuntimeError(f"Unexpected runtime artifact: {path.name}")
    return path


def load_provider():
    root = Path(os.environ["LFM3_RUNTIME"]).resolve(strict=True)
    package = root / "compliaid_ai"
    profile = json.loads(pinned(package / "deployment_profile.json",
        "4c6a58e88f6c37f3a9bf283d02b12c90cf0f4937d4795376870de2c04eabf96f").read_bytes())
    path = pinned(package / "cpu_provider.py", "4a55693e980e0bb55c6bda66e476bcf72a0c89feda806029f625b404b6192cbf")
    spec = importlib.util.spec_from_file_location("verified_cpu_provider", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    provider = module.CPUProvider(os.getenv("LFM3_MODEL", root / "ai_artifacts/base"),
        os.getenv("LFM3_ADAPTER", root / "ai_artifacts/first_stage"), profile,
        threads=bounded("LFM3_THREADS", 4, 4), deadline=bounded("LFM3_DEADLINE", 120, 300))
    provider.load("FP16")
    return provider, module.token_ids


def bounded(name, default, maximum):
    value = int(os.getenv(name, default))
    if not 1 <= value <= maximum:
        raise ValueError(f"Invalid {name}")
    return value


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *args):
        pass

    def reply(self, status, value):
        data = json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        if hmac.compare_digest(self.headers.get("Authorization", "").encode(), self.server.auth):
            return True
        self.reply(401, {})
        return False

    def do_GET(self):
        if not self.authorized():
            return
        if self.path == "/health":
            self.reply(200, {"alive": True})
        elif self.path == "/ready" and self.server.provider and not self.server.provider.fatal:
            self.reply(200, self.server.provider.identity())
        elif self.path == "/diagnostics":
            self.reply(200, getattr(self.server, "last_metrics", {}))
        else:
            self.reply(503, {})

    def do_POST(self):
        if not self.authorized():
            return
        p = self.server.provider
        if self.path != "/generate" or not p or p.fatal:
            return self.reply(503, {})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 131072:
                return self.reply(413, {})
            body = json.loads(self.rfile.read(size))
            expected = p.identity()
            if body["expected"] != expected:
                return self.reply(409, {})
            count = len(self.server.tokens(p.tok, body["messages"]))
            # The verified loop has fixed caps. Accept only prompts whose native
            # generation budget fits both configured limits.
            budget = min(320, 1024 - count)
            if budget < 96 or budget > self.server.output or count + budget > self.server.context:
                return self.reply(422, {})
            output, metrics = p.generate(body["messages"], body["schema"], expected)
        except TimeoutError:
            return self.reply(504, {"error": "generation_timeout"})
        except (TypeError, ValueError, KeyError):
            return self.reply(422, {})
        except Exception:
            return self.reply(503, {})
        finally:
            attempt = p.last if isinstance(p.last, dict) else {}
            self.server.last_metrics = {key: attempt[key] for key in
                ("prompt_tokens", "generated_tokens", "termination", "error", "seconds") if key in attempt}
            p.last = None
        self.reply(200, dict(identity=expected, output=output, metrics=metrics))


def main():
    secret = os.environ["LFM3_SECRET"]
    if len(secret) < 32:
        raise ValueError("Set a random local service credential")
    with HTTPServer(("127.0.0.1", bounded("LFM3_PORT", 18765, 65535)), Handler) as server:
        server.auth = ("Bearer " + secret).encode()
        server.context = bounded("LFM3_CONTEXT", 1024, 1024)
        server.output = bounded("LFM3_OUTPUT", 320, 320)
        server.provider = None
        if os.getenv("LFM3_ENABLE_INFERENCE") == "1":
            server.provider, server.tokens = load_provider()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
