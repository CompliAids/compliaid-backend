"""Loopback development API with room for concurrent dashboard reads."""
import os
from pathlib import Path
import sys
from django.core.management import execute_from_command_line
from django.core.servers.basehttp import WSGIServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
WSGIServer.request_queue_size = 128
if __name__ == "__main__":
    port=int(os.environ.get("COMPLIAID_DEV_API_PORT","8765"))
    if not 1024<=port<=65535:raise ValueError("Invalid local API port")
    execute_from_command_line(["manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"])
