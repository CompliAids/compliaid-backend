# CompliAid backend

Frontend repository: [CompliAid Next.js frontend](https://github.com/CompliAids/frontend/tree/dev). It is versioned and pushed separately from this Django repository.

API-first Django backend for a Nigerian cybersecurity and privacy compliance evidence platform. Python 3.12, Django 5.2 and SQLite with a hash-addressed regulatory library and private document storage.

The backend supports accounts/MFA and workspace permissions, organisation verification, reviewed regulatory publication, cited evidence and assessments, compliance planning, independent review, remediation/retesting, notifications, audit packs, jobs, storage quarantine, retention/legal holds, workspace closure, recovery and operational controls. All 29 catalogue control IDs have documented bounded evidence contracts. Legal applicability, held source branches and human Met approval remain separate.

## Run locally

From the project root with your Python environment activated:

```powershell
python -m pip install -r backend/requirements.txt
python manage.py migrate
python manage.py library import
python manage.py runserver 127.0.0.1:8765
```

API base: `http://127.0.0.1:8765/v1`. Authentication is required by default. Use the signup, verification, login and workspace APIs described in [accounts documentation](backend/AUTH_API.md). Reviewed source packages require independent publication; importing the research archive does not approve it.

Uploads use the configured quarantine scanner (ClamAV by default). Install/configure the scanner before attempting document intake; [private storage documentation](backend/PRIVATE_STORAGE_API.md) explains release and permission checks. Background processing uses the existing `process_jobs` management command; see [jobs](backend/JOBS_API.md).

Runtime databases, private uploads, backups, keys, logs and the local virtual environment are intentionally excluded from Git. Regulatory source files and fictional test fixtures are included for reproducible library import and backend tests. Preserve archived filenames and hashes.

The archived NIST informative-references HTML page is excluded because its embedded third-party content triggers GitHub secret protection. Its original retrieval metadata/hash remain in the source register, and the local original is unchanged. A fresh checkout reports that optional HTML source as unavailable during library import; the separately archived NIST PDF and executable control source packages are included. Do not treat the omitted page as an available or approved source.

## Validate

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test tests.test_catalogue_controls --noinput
```

The complete automated suite can be run with `python manage.py test tests --noinput`; model-quality/runtime integration checks have their own prerequisites. Unit/API test results do not establish deployment, professional approval or model-quality acceptance.

## Documentation

- [Backend overview and API documentation](backend/README.md)
- [Backend architecture](BACKEND_ARCHITECTURE.md)
- [Remaining-work checklist](SOFTWARE_ROADMAP.md)
- [Final 14 controls, requirement contracts and source boundaries](backend/CATALOGUE_COMPLETION_API.md)
- [Fictional catalogue packets](research/fixtures/catalogue/README.md)
- [Source register](research/01-source-register.md)
- [Substantive lawyer/DPCO review document and review-pack preparation](research/ITEM_9_REVIEW_PACK.md)
- [Security configuration](backend/SECURITY_API.md)
- [Security posture integration and sandbox snapshot](backend/SECURITY_POSTURE_API.md)

Provider selection/actual collectors, further AI quality work, combined manual testing, regulatory/professional acceptance and deployed release acceptance remain open. Historical research and legacy local-workspace instructions do not override the API-first direction or current security controls.
