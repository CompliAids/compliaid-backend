"""Protocol/timeout regressions and quarantine integration; no installed antivirus required."""
from datetime import timedelta
import io
import json
from pathlib import Path
import socket
import socketserver
import struct
import subprocess
import tempfile
import threading
import time
from unittest.mock import MagicMock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from backend import jobs, models, monitoring, private_storage, service
from backend.scanning import ClamAVScanner, ClamdScanner, ScanUnavailable
from config.security_config import bounded_integer, clamd_endpoint
from .private_support import PrivateStorageTestMixin
from .security_support import login


@override_settings(CLAMSCAN_HEALTH_CACHE_SECONDS=0)
class ScannerAdapterTests(SimpleTestCase):
    def socket_reply(self, reply):
        sock=MagicMock()
        sock.recv.side_effect=[reply,b'']
        return sock

    def test_daemon_accepts_only_exact_clean_and_found_verdicts(self):
        for reply,expected in [(b'stream: OK\0','clean'),(b'stream: Eicar-Test-Signature FOUND\0','infected'),
                               (b'stream: Heuristics.Limits.Exceeded.MaxScanSize FOUND\0','infected')]:
            sock=self.socket_reply(reply)
            with self.subTest(reply=reply), patch('backend.scanning.socket.socket',return_value=sock):
                self.assertEqual(ClamdScanner().stream(io.BytesIO(b'fictional'),time.monotonic()+5),expected)
                self.assertEqual(sock.sendall.call_args_list[0].args,(b'zINSTREAM\0',))
                self.assertEqual(sock.sendall.call_args_list[1].args,(struct.pack('!I',9)+b'fictional',))
                self.assertEqual(sock.sendall.call_args_list[-1].args,(b'\0\0\0\0',))
                sock.close.assert_called_once()

    def test_malformed_truncated_multiple_and_error_replies_never_release(self):
        for reply in (b'',b'OK\0',b'stream: OK',b'stream: OK\0stream: ERROR\0',b'stream: OK\0extra',
                      b'INSTREAM size limit exceeded. ERROR\0',b'stream: scan failed ERROR\0',b'COMMAND UNAVAILABLE\0',b'X'*4097):
            with self.subTest(reply=reply[:45]), patch('backend.scanning.socket.socket',return_value=self.socket_reply(reply)):
                with self.assertRaises(ScanUnavailable): ClamdScanner().stream(io.BytesIO(b'data'),time.monotonic()+5)

    def test_connect_send_and_read_outages_are_safe_and_close_the_connection(self):
        for operation in ('connect','sendall','recv'):
            sock=self.socket_reply(b'stream: OK\0')
            getattr(sock,operation).side_effect=socket.timeout('PRIVATE SOCKET DETAIL')
            with self.subTest(operation=operation), patch('backend.scanning.socket.socket',return_value=sock):
                with self.assertRaises(ScanUnavailable) as error: ClamdScanner().stream(io.BytesIO(b'data'),time.monotonic()+5)
                self.assertNotIn('PRIVATE SOCKET DETAIL',str(error.exception))
                sock.close.assert_called_once()

    def test_total_deadline_does_not_reset_for_each_reply_chunk(self):
        sock=MagicMock();sock.recv.return_value=b's'
        with patch('backend.scanning.socket.socket',return_value=sock), patch('backend.scanning.time.monotonic',side_effect=range(20)):
            with self.assertRaisesRegex(ScanUnavailable,'deadline'):
                ClamdScanner().stream(io.BytesIO(b'data'),7)
        self.assertLess(sock.recv.call_count,7)

    def test_health_requires_ping_and_a_real_probe_scan(self):
        ping=self.socket_reply(b'PONG\0');scan=self.socket_reply(b'stream: OK\0')
        with patch('backend.scanning.socket.socket',side_effect=[ping,scan]): self.assertTrue(ClamdScanner().health())
        self.assertEqual(ping.sendall.call_args.args,(b'zPING\0',))
        self.assertIn(ClamdScanner.probe,b''.join(c.args[0] for c in scan.sendall.call_args_list))
        for reply in (b'stream: unavailable ERROR\0',b'stream: Eicar-Test-Signature FOUND\0'):
            with patch('backend.scanning.socket.socket',side_effect=[self.socket_reply(b'PONG\0'),self.socket_reply(reply)]):
                self.assertFalse(ClamdScanner().health())
        with patch('backend.scanning.socket.socket',return_value=self.socket_reply(b'not PONG\0')):
            self.assertFalse(ClamdScanner().health())

    @override_settings(MONITOR_SCANNER_TIMEOUT=5,CLAMD_CONNECT_TIMEOUT=2)
    def test_health_uses_one_short_budget_for_both_connections(self):
        ping=self.socket_reply(b'PONG\0');scan=self.socket_reply(b'stream: OK\0')
        with patch('backend.scanning.socket.socket',side_effect=[ping,scan]), patch('backend.scanning.time.monotonic',return_value=100):
            self.assertTrue(ClamdScanner().health())
        self.assertEqual(ping.settimeout.call_args_list[0].args,(2,))
        self.assertEqual(scan.settimeout.call_args_list[0].args,(2,))
        self.assertTrue(all(0<c.args[0]<=5 for sock in (ping,scan) for c in sock.settimeout.call_args_list))

    @override_settings(DOCUMENT_SCAN_TIMEOUT=80,CLAMSCAN_HEALTH_TIMEOUT=70,MONITOR_SCANNER_TIMEOUT=2)
    def test_standalone_scan_and_health_have_separate_realistic_timeouts(self):
        with patch('backend.scanning.subprocess.run') as run:
            run.return_value.returncode=0
            self.assertEqual(ClamAVScanner().scan(Path('fictional.bin')),'clean')
            self.assertEqual(run.call_args.kwargs['timeout'],80)
            self.assertTrue(ClamAVScanner().health())
            self.assertEqual(run.call_args.kwargs['timeout'],70)
            self.assertIn('--alert-exceeds-max=yes',run.call_args.args[0])
        for code in (1,2,99):
            with patch('backend.scanning.subprocess.run') as run:
                run.return_value.returncode=code
                self.assertFalse(ClamAVScanner().health())
        with patch('backend.scanning.subprocess.run',side_effect=subprocess.TimeoutExpired('scanner',70)):
            self.assertFalse(ClamAVScanner().health())

    @override_settings(CLAMSCAN_HEALTH_CACHE_SECONDS=15)
    def test_standalone_readiness_cache_never_substitutes_for_an_upload_scan(self):
        with patch('backend.scanning._health_cache',None),patch('backend.scanning.subprocess.run') as run:
            run.return_value.returncode=0
            self.assertTrue(ClamAVScanner().health())
            self.assertTrue(ClamAVScanner().health())
            self.assertEqual(run.call_count,1)
            run.return_value.returncode=2
            with self.assertRaises(ScanUnavailable): ClamAVScanner().scan(Path('fictional.bin'))
            self.assertEqual(run.call_count,2)

    def test_concurrent_standalone_probe_does_not_spawn_another_engine(self):
        from backend import scanning
        with patch('backend.scanning._health_cache',None),patch('backend.scanning.subprocess.run') as run:
            scanning._health_lock.acquire()
            try:self.assertFalse(ClamAVScanner().health())
            finally:scanning._health_lock.release()
            run.assert_not_called()

    def test_stream_limit_is_enforced_without_returning_a_verdict(self):
        with patch('backend.scanning.LIMIT',4), patch('backend.scanning.socket.socket',return_value=self.socket_reply(b'stream: OK\0')):
            with self.assertRaisesRegex(ScanUnavailable,'limit'):
                ClamdScanner().stream(io.BytesIO(b'too large'),time.monotonic()+5)

    def test_file_open_errors_are_generic(self):
        with self.assertRaises(ScanUnavailable) as error: ClamdScanner().scan(Path('does-not-exist-private-path'))
        self.assertNotIn('private-path',str(error.exception))

    def test_unix_socket_transport_does_not_send_a_path_command(self):
        if not hasattr(socket,'AF_UNIX'): self.skipTest('Unix sockets unavailable on this platform')
        sock=self.socket_reply(b'stream: OK\0')
        with override_settings(CLAMD_SOCKET=str(Path.cwd()/'fictional-clamd.sock')), patch('backend.scanning.socket.socket',return_value=sock) as factory:
            ClamdScanner().stream(io.BytesIO(b'bytes'),time.monotonic()+5)
        self.assertEqual(factory.call_args.args,(socket.AF_UNIX,socket.SOCK_STREAM))
        sock.connect.assert_called_once_with(str(Path.cwd()/'fictional-clamd.sock'))
        self.assertEqual(sock.sendall.call_args_list[0].args,(b'zINSTREAM\0',))

    def test_scanner_configuration_rejects_invalid_bounds_and_remote_tcp(self):
        for raw in ('0','-1','garbage','601'):
            with self.assertRaises(RuntimeError): bounded_integer('SCAN_TIMEOUT',raw,600)
        self.assertEqual(bounded_integer('SCAN_TIMEOUT','120',600),120)
        for host,path in (('0.0.0.0',''),('198.51.100.8',''),('scanner.example.com',''),('127.0.0.1','relative.sock')):
            with self.assertRaises(RuntimeError): clamd_endpoint(host,path)
        self.assertEqual(clamd_endpoint('localhost',''),('127.0.0.1',''))
        self.assertEqual(clamd_endpoint('::1',''),('::1',''))

    def test_real_loopback_transport_frames_bytes_and_reads_fragmented_responses(self):
        observations=[]
        class Handler(socketserver.BaseRequestHandler):
            def read_exact(self,count):
                value=b''
                while len(value)<count:
                    block=self.request.recv(count-len(value))
                    if not block: raise OSError('truncated fixture request')
                    value+=block
                return value
            def handle(self):
                command=b''
                while not command.endswith(b'\0'): command+=self.read_exact(1)
                data=b''
                if command==b'zINSTREAM\0':
                    while True:
                        length=struct.unpack('!I',self.read_exact(4))[0]
                        if length==0: break
                        data+=self.read_exact(length)
                observations.append((command,data))
                response=b'PONG\0' if command==b'zPING\0' else b'stream: OK\0'
                self.request.sendall(response[:3]);self.request.sendall(response[3:])
        with socketserver.TCPServer(('127.0.0.1',0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with override_settings(CLAMD_HOST='127.0.0.1',CLAMD_PORT=server.server_address[1],CLAMD_SOCKET=''):
                    scanner=ClamdScanner()
                    self.assertTrue(scanner.health())
                    with tempfile.TemporaryDirectory() as tmp:
                        path=Path(tmp)/'private-name-not-sent.bin';path.write_bytes(b'fictional evidence')
                        self.assertEqual(scanner.scan(path),'clean')
            finally:
                server.shutdown();thread.join(timeout=2)
        self.assertEqual(observations,[(b'zPING\0',b''),(b'zINSTREAM\0',ClamdScanner.probe),(b'zINSTREAM\0',b'fictional evidence')])


@override_settings(LOCAL_DEV=False,DOCUMENT_SCAN_TIMEOUT=120)
class ScannerQuarantineTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp()
        self.user=get_user_model().objects.create(username='scanner@example.com',email='scanner@example.com')
        models.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace=models.Workspace.objects.create(name='Fictional scanner workspace',created_by=self.user)
        models.Membership.objects.create(user=self.user,workspace=self.workspace,role='owner')
        models.Control.objects.create(id='C08',title='Access review',mapping='B02',owner_evidence='',procedure='')
        self.case=models.Assessment.objects.create(id='scanner-case',workspace=str(self.workspace.pk),entity='Fictional',
            application='Test',environment='test',start='2026-01-01',end='2026-03-31',control='C08')
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost');login(self.client,self.user)
        self.path='/v1/assessments/scanner-case/evidence'

    def upload(self, queued=False):
        token=self.client.get('/v1/auth/csrf').json()['csrfToken']
        return self.client.post(self.path+('/jobs' if queued else '')+'?filename=fictional.txt',data=b'fictional evidence',
            content_type='application/octet-stream',HTTP_X_WORKSPACE_ID=str(self.workspace.pk),HTTP_X_CSRFTOKEN=token)

    def test_daemon_timeout_keeps_upload_quarantined_without_extraction_or_download(self):
        with (override_settings(DOCUMENT_SCANNER='backend.scanning.ClamdScanner'),
              patch('backend.scanning.socket.socket',side_effect=OSError('PRIVATE DETAILS')),
              patch('backend.service.extract',side_effect=AssertionError('Must not parse quarantined evidence'))):
            response=self.upload()
        self.assertEqual(response.status_code,200,response.content)
        version=models.Evidence.objects.select_related('blob').get(pk=response.json()['id'])
        self.assertEqual(version.blob.state,'scan_failed')
        self.assertEqual(models.Exhibit.objects.count(),0)
        denied=self.client.get(self.path+'/'+version.pk+'/original',HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(denied.status_code,409)
        self.assertNotIn('PRIVATE DETAILS',response.content.decode())

    def test_daemon_detection_blocks_and_exact_clean_result_releases_same_bytes(self):
        for response_bytes,expected in ((b'stream: Limit.Exceeded FOUND\0','infected'),(b'stream: OK\0','clean')):
            sock=MagicMock();sock.recv.side_effect=[response_bytes,b'']
            blob=private_storage.store(str(self.workspace.pk),b'fictional evidence','fixture')
            with override_settings(DOCUMENT_SCANNER='backend.scanning.ClamdScanner'),patch('backend.scanning.socket.socket',return_value=sock):
                if expected=='infected':
                    with self.assertRaises(service.Conflict): private_storage.scan(blob,'fixture')
                else: private_storage.scan(blob,'fixture')
            blob.refresh_from_db();self.assertEqual(blob.state,expected)

    def test_daemon_outage_retries_and_recovers_without_skipping_quarantine(self):
        response=self.upload(queued=True)
        self.assertEqual(response.status_code,202)
        with override_settings(DOCUMENT_SCANNER='backend.scanning.ClamdScanner'),patch('backend.scanning.socket.socket',side_effect=socket.timeout('outage')):
            self.assertEqual(jobs.perform_one('outage-worker'),'retry_wait')
        job=models.BackgroundJob.objects.get(pk=response.json()['id'])
        self.assertEqual(job.error_code,'scanner_unavailable')
        self.assertEqual(models.Exhibit.objects.count(),0)
        models.BackgroundJob.objects.filter(pk=job.pk).update(available_at=timezone.now()-timedelta(seconds=1))
        sock=MagicMock();sock.recv.side_effect=[b'stream: OK\0',b'']
        with override_settings(DOCUMENT_SCANNER='backend.scanning.ClamdScanner'),patch('backend.scanning.socket.socket',return_value=sock):
            self.assertEqual(jobs.perform_one('recovered-worker'),'succeeded')
        job.refresh_from_db();job.evidence.refresh_from_db()
        self.assertEqual(job.evidence.blob.state,'clean')
        self.assertEqual(models.Exhibit.objects.count(),1)

    def test_long_scan_job_gets_sufficient_lease_and_old_publication_is_fenced(self):
        response=self.upload(queued=True)
        self.assertEqual(response.status_code,202)
        with override_settings(DOCUMENT_SCAN_TIMEOUT=300): job=jobs.claim('fixture-scanner',lease_seconds=30)
        self.assertGreaterEqual((job.lease_until-timezone.now()).total_seconds(),359)
        models.BackgroundJob.objects.filter(pk=job.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertFalse(jobs.complete(job.pk,job.lease_token,None))
        self.assertEqual(models.Exhibit.objects.count(),0)

    def test_readiness_uses_scan_result_not_ping_and_never_reads_customer_files(self):
        ping=MagicMock();ping.recv.side_effect=[b'PONG\0',b'']
        scan=MagicMock();scan.recv.side_effect=[b'stream: engine unavailable ERROR\0',b'']
        with (override_settings(DOCUMENT_SCANNER='backend.scanning.ClamdScanner'),
              patch('backend.scanning.socket.socket',side_effect=[ping,scan]),
              patch('backend.private_storage.read',side_effect=AssertionError('Health must not read customer files'))):
            self.assertFalse(monitoring.probe_scanner()['ok'])
