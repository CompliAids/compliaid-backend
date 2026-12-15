# Scanner adapters and readiness

Both adapters preserve quarantine, evidence hashes, scan revisions, worker fencing and permission-checked downloads. A timeout, connection error or unsupported response cannot release evidence. No new endpoint or database migration is required.

## Select a local clamd service

Set the same configuration in the API and worker terminals before starting them:

```powershell
$env:DOCUMENT_SCANNER = 'backend.scanning.ClamdScanner'
$env:CLAMD_HOST = '127.0.0.1'
$env:CLAMD_PORT = '3310'
python manage.py runserver 127.0.0.1:8765
```

In the worker terminal, set those environment variables too, then run `python manage.py process_jobs --watch`.

This selects an already installed, configured daemon. It does not install or launch ClamAV. For Unix deployments, set `CLAMD_SOCKET` to an absolute local Unix socket path instead; socket permissions must allow only the intended service accounts. TCP is restricted to numeric loopback addresses; `localhost` is normalized to `127.0.0.1`. Public/remote TCP and relative socket paths fail startup. Clamd TCP is unauthenticated and unencrypted, so do not expose it through a public listener or forwarding proxy.

Configure the daemon itself with `TCPAddr 127.0.0.1` and `TCPSocket 3310`, or an appropriately protected `LocalSocket`. Its policy must enable `ScanArchive yes` and `AlertExceedsMax yes`, with suitable archive/scan limits. Set `StreamMaxLength` at least as large as the backend's 5 MiB upload limit (for example, `6M`). Keep its signature database current using the supported ClamAV update process, such as freshclam. The client cannot set or verify all daemon engine policy through INSTREAM. These are deployment prerequisites, not configuration applied by Django.

## Settings and deadlines

| Environment variable | Default | Accepted range |
|---|---|---|
| `DOCUMENT_SCANNER` | `backend.scanning.ClamAVScanner` | Explicit adapter import path |
| `DOCUMENT_SCAN_TIMEOUT` | 120 seconds | 1–600 |
| `CLAMD_HOST` | `127.0.0.1` | Loopback IP or `localhost` |
| `CLAMD_PORT` | 3310 | 1–65535 |
| `CLAMD_SOCKET` | Empty | Absolute local Unix socket path |
| `CLAMD_CONNECT_TIMEOUT` | 3 seconds | 1–30 |
| `MONITOR_SCANNER_TIMEOUT` | 5 seconds | 1–60 |
| `CLAMSCAN_PATH` | `clamscan` | Installed executable path |
| `CLAMSCAN_HEALTH_TIMEOUT` | 90 seconds | 1–600 |
| `CLAMSCAN_HEALTH_CACHE_SECONDS` | 15 seconds | 1–60 |

The default standalone adapter is retained. Its scan and readiness subprocesses have separate deadlines because each invocation loads the engine and signatures. Readiness runs a harmless probe, caches its success or failure for the configured interval in each process, and permits only one cold readiness probe at a time. A concurrent uncached probe returns unready. Cache staleness is bounded by the interval; every uploaded file still receives its own scan. Standalone readiness can take up to its full deadline, so use clamd when deployment readiness probes require short responses.

Clamd uses a single monotonic deadline for the whole scan, including connect, upload and reply. The connection timeout is capped by the remaining budget. It sends file bytes using NUL-terminated INSTREAM framing, never a private filesystem path. Responses are bounded to 4096 bytes; only an exact clean reply releases evidence. Detection and engine-limit alerts block it. Errors, malformed/truncated replies and timeouts leave it quarantined. There is no fallback that treats an unavailable scanner as clean.

Clamd readiness requires PING/PONG followed by a harmless INSTREAM scan, sharing one readiness deadline. It never reads customer evidence. Liveness remains independent of scanner readiness. A successful probe establishes service responsiveness and ability to scan that probe; it does not establish signature freshness, detection efficacy or the intended daemon policy.

Scan-bearing job leases are at least the scan deadline plus 60 seconds. Outages use the existing bounded retry workflow; stale attempts remain fenced from publication. Configure longer leases for processing that needs more than this margin. API/server request deadlines must also accommodate synchronous scans; queued uploads avoid holding an HTTP request through processing.

## Verification

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests.test_scanner_adapters tests.test_private_storage tests.test_monitoring tests.test_jobs --noinput
python manage.py test tests.test_collector_bundles tests.test_collector_recovery --noinput
```

Regression tests exercise protocol framing, fragmented responses over a real local test socket, total deadlines, malformed responses, readiness, quarantine, worker retries and stale leases. The socket server is a fictional daemon, not antivirus software. A live installed ClamAV/clamd scan and deployment RAM/latency benchmark remain separate checks. The full backend suite and combined manual testing remain deferred.

Protocol and deployment references: [Clamd protocol](https://docs.clamav.net/manual/Usage/ClamdProtocol.html), [ClamAV scanning guide](https://docs.clamav.net/manual/Usage/Scanning.html), [ClamAV configuration](https://docs.clamav.net/manual/Usage/Configuration.html).
