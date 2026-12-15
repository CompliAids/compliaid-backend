"""Bounded ClamAV adapter. No fallback can silently label an unscanned file clean."""
import subprocess
import tempfile
import io
import re
import socket
import struct
import time
import threading
from contextlib import contextmanager
from pathlib import Path
from django.conf import settings
from .evidence import ExtractionUnavailable, LIMIT


class ScanUnavailable(ExtractionUnavailable):
    pass


_health_lock=threading.Lock()
_health_cache=None


class ClamAVScanner:
    name = "clamav-command"

    def health(self):
        # Avoid spawning repeated cold engines from concurrent public readiness probes.
        # This caches readiness only: every evidence file still gets its own scan.
        global _health_cache
        key=(settings.CLAMSCAN_PATH,settings.CLAMSCAN_HEALTH_TIMEOUT)
        cached=_health_cache
        if cached and cached[0]==key and time.monotonic()<cached[1]: return cached[2]
        if not _health_lock.acquire(blocking=False): return False
        try:
            cached=_health_cache
            if cached and cached[0]==key and time.monotonic()<cached[1]: return cached[2]
            try:
                with tempfile.TemporaryDirectory(prefix="compliance-scanner-health-") as directory:
                    path = Path(directory)/"probe.txt"
                    path.write_bytes(b"scanner-readiness-probe")
                    result = subprocess.run([settings.CLAMSCAN_PATH,"--no-summary","--alert-exceeds-max=yes",str(path)],stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,timeout=settings.CLAMSCAN_HEALTH_TIMEOUT,check=False)
                    healthy=result.returncode==0
            except (OSError,subprocess.SubprocessError): healthy=False
            _health_cache=(key,time.monotonic()+settings.CLAMSCAN_HEALTH_CACHE_SECONDS,healthy)
            return healthy
        finally:
            _health_lock.release()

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


class ClamdScanner:
    """Bounded INSTREAM over local IPC; never sends private paths or falls back to clean."""
    name = "clamav-daemon"
    reply_limit = 4096
    probe = b"compliaid-scanner-readiness-probe"

    @staticmethod
    def remaining(deadline):
        value=deadline-time.monotonic()
        if value<=0: raise ScanUnavailable("Scanner deadline exceeded")
        return value

    @contextmanager
    def connection(self, deadline):
        endpoint=settings.CLAMD_SOCKET
        sock=None
        try:
            family=socket.AF_UNIX if endpoint else socket.AF_INET6 if ':' in settings.CLAMD_HOST else socket.AF_INET
            sock=socket.socket(family,socket.SOCK_STREAM)
            sock.settimeout(min(settings.CLAMD_CONNECT_TIMEOUT,self.remaining(deadline)))
            sock.connect(endpoint or (settings.CLAMD_HOST,settings.CLAMD_PORT))
            yield sock
        except (OSError, AttributeError):
            raise ScanUnavailable("Scanner unavailable") from None
        finally:
            if sock is not None: sock.close()

    def send(self, sock, data, deadline):
        sock.settimeout(self.remaining(deadline));sock.sendall(data)

    def reply(self, sock, deadline):
        result=bytearray()
        while True:
            sock.settimeout(self.remaining(deadline))
            block=sock.recv(min(1024,self.reply_limit+1-len(result)))
            if not block: break
            result.extend(block)
            if len(result)>self.reply_limit: raise ScanUnavailable("Invalid scanner response")
        if not result or not result.endswith(b'\0') or result.count(b'\0')!=1:
            raise ScanUnavailable("Invalid scanner response")
        return bytes(result)

    def stream(self, source, deadline):
        with self.connection(deadline) as sock:
            self.send(sock,b'zINSTREAM\0',deadline)
            size=0
            while True:
                self.remaining(deadline)
                block=source.read(65536)
                if not block: break
                size+=len(block)
                if size>LIMIT: raise ScanUnavailable("Scanner input exceeds upload limit")
                self.send(sock,struct.pack('!I',len(block))+block,deadline)
            self.send(sock,b'\0\0\0\0',deadline)
            response=self.reply(sock,deadline)
        if response==b'stream: OK\0': return 'clean'
        if re.fullmatch(rb'stream: [^\r\n\x00]+ FOUND\x00',response): return 'infected'
        raise ScanUnavailable("Scanner did not return a supported verdict")

    def scan(self, path):
        deadline=time.monotonic()+settings.DOCUMENT_SCAN_TIMEOUT
        try:
            with Path(path).open('rb') as source:
                return self.stream(source,deadline)
        except OSError:
            raise ScanUnavailable("Scanner unavailable") from None

    def health(self):
        # One total deadline, not a fresh timeout for every byte or operation.
        deadline=time.monotonic()+settings.MONITOR_SCANNER_TIMEOUT
        try:
            with self.connection(deadline) as sock:
                self.send(sock,b'zPING\0',deadline)
                if self.reply(sock,deadline)!=b'PONG\0': return False
            return self.stream(io.BytesIO(self.probe),deadline)=='clean'
        except (ScanUnavailable,OSError):
            return False
