# Antivirus removal

ClamAV is no longer part of CompliAid. The engine, signature databases, daemon scripts, scanner adapters, scan jobs and readiness dependency have been removed.

Uploads are stored privately as Available, then extracted and reviewed. Available is not an antivirus verdict. No file is labelled Clean by the new pipeline. Size/type limits, bounded parsers, tenant permissions, immutable hashes, manual holds, retention controls and independent compliance review remain active.

Migration 0044 converts old pending scanner states to Available, cancels old scan-only jobs and requeues extraction jobs blocked only by the removed scanner. Existing infected findings become manual holds; original documents and historical verdict records are retained for audit history. Manual hold/release actions continue to record their reasons in the existing history table; they are not antivirus verdicts. Legacy scan_revision columns remain as content-generation fences for historical review snapshots, not as a scanner dependency.

Normal local startup needs only the API, frontend and processing worker. There is no antivirus service or environment setup step:

```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8765
.\.venv\Scripts\python.exe manage.py process_jobs --watch
npm.cmd --prefix frontend run dev
```

Evidence scan endpoints have been removed. A native manager can explicitly release a manual evidence hold through POST /v1/assessments/{case}/evidence/{id}/release with a reason. Returned-document hold/release controls use /security and still require customer authority and fresh review where applicable.
