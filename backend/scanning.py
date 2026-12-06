"""Bounded ClamAV adapter. No fallback can silently label an unscanned file clean."""
import subprocess
import tempfile
from pathlib import Path
from django.conf import settings
from .evidence import ExtractionUnavailable


class ScanUnavailable(ExtractionUnavailable):
    pass


class ClamAVScanner:
    name = "clamav-command"

    def health(self):
        # Exercise the scanner and its definitions with an empty, non-customer probe.
        with tempfile.TemporaryDirectory(prefix="compliance-scanner-health-") as directory:
            path = Path(directory)/"probe.txt"
            path.write_bytes(b"scanner-readiness-probe")
            try:
                result = subprocess.run([settings.CLAMSCAN_PATH,"--no-summary",str(path)],stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,timeout=settings.MONITOR_SCANNER_TIMEOUT,check=False)
                return result.returncode==0
            except (OSError,subprocess.SubprocessError): return False

    def scan(self, path):
        try:
            result = subprocess.run([settings.CLAMSCAN_PATH, "--no-summary", "--alert-exceeds-max=yes", str(path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=settings.DOCUMENT_SCAN_TIMEOUT,
                check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ScanUnavailable("Scanner unavailable") from exc
        if result.returncode == 0:
            return "clean"
        if result.returncode == 1:
            return "infected"
        raise ScanUnavailable("Scanner failed")
