# Private document storage

Originals are immutable workspace-bound private objects. Uploads are available for document extraction without an antivirus service. No automatic malware scanning or Clean verdict is performed.

- Normal originals have state `available`; generated archives have state `generated`.
- Size, supported-type and bounded extraction limits remain enforced.
- Every read validates tenant ownership, storage purpose and the original SHA-256/size.
- Manual `held`, retention `purging` and `purged` states block reads and processing.
- Collector archives remain dependent on successful member processing.
- Legal holds, retention approval and private ACL configuration remain unchanged.

`GET /v1/assessments/{case}/evidence/{id}/storage` returns availability, hash, size and document revision. `POST .../quarantine` places a manual hold with a reason; `POST .../release` releases that hold after byte-integrity checks. These actions require native manager authority. There is no `/scan` endpoint.

Historical scan tables/columns remain to preserve existing audit records and revision fences. They are not invoked by new uploads. See [antivirus removal](../ANTIVIRUS_REMOVAL.md).
