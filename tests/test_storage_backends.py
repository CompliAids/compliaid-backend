"""Adapter contract tests use fictional bytes only; no cloud/provider dependencies."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.db import transaction
from django.test import TestCase, override_settings

from backend import models, monitoring, private_storage, recovery, service, storage_checks
from backend.storage_backends import PrivateStorageBackend, backend_for
from .private_support import PrivateStorageTestMixin


class MemoryStorage(PrivateStorageBackend):
    """Test-only non-filesystem backend; deliberately offers no local-path capability."""
    objects = {}
    events = []
    corrupt_scan = False

    def create(self, blob, data):
        if blob.object_key in self.objects:
            raise FileExistsError()
        self.objects[blob.object_key] = bytes(data)
        self.events.append("create")

    def read(self, blob):
        self.events.append("read")
        if blob.object_key not in self.objects:
            raise FileNotFoundError()
        return self.objects[blob.object_key][:blob.size+1]

    def exists(self, blob):
        return blob.object_key in self.objects

    def delete(self, blob):
        self.events.append("delete")
        self.objects.pop(blob.object_key, None)

    @contextmanager
    def scan_file(self, blob):
        with tempfile.TemporaryDirectory(dir=Path(settings.PRIVATE_DOCUMENT_ROOT).parent) as folder:
            path = Path(folder)/"scan.bin"
            path.write_bytes(b"tampered" if self.corrupt_scan else self.objects[blob.object_key])
            self.events.append("scan")
            yield path
        self.events.append("scan_cleanup")

    def health(self):
        return dict(ok=True, code="storage_available")


BACKENDS = {"local": "backend.storage_backends.LocalPrivateStorage", "fixture": "tests.test_storage_backends.MemoryStorage"}


@override_settings(PRIVATE_STORAGE_BACKENDS=BACKENDS)
class StorageBackendTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        MemoryStorage.objects.clear()
        MemoryStorage.events.clear()
        MemoryStorage.corrupt_scan = False

    def store(self, **kwargs):
        return private_storage.store("fictional-workspace", b"fictional evidence", "fixture", **kwargs)

    def test_existing_local_blobs_remain_local_when_default_changes(self):
        old = self.store(purpose="audit_pack")
        self.assertEqual(old.storage_backend, "local")
        with override_settings(PRIVATE_STORAGE_DEFAULT="fixture"):
            new = self.store(purpose="audit_pack")
            self.assertEqual(new.storage_backend, "fixture")
            self.assertEqual(private_storage.read(old, old.workspace), b"fictional evidence")
        self.assertEqual(private_storage.read(new, new.workspace), b"fictional evidence")
        with self.assertRaises(service.Conflict):
            private_storage.path_for(new)

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_nonlocal_quarantine_workspace_and_integrity_gates(self):
        blob = self.store()
        with self.assertRaises(service.Missing):
            private_storage.read(blob, "other-workspace", True)
        with self.assertRaises(service.Conflict):
            private_storage.read(blob, blob.workspace)
        self.assertNotIn("read", MemoryStorage.events)
        private_storage.scan(blob, "fixture")
        blob.refresh_from_db()
        self.assertEqual(blob.state, "clean")
        self.assertIn("scan_cleanup", MemoryStorage.events)
        self.assertEqual(private_storage.read(blob, blob.workspace), b"fictional evidence")
        MemoryStorage.objects[blob.object_key] = b"changed"
        with self.assertRaises(service.Conflict):
            private_storage.read(blob, blob.workspace)

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_materialized_scanner_bytes_must_match_original(self):
        blob = self.store()
        MemoryStorage.corrupt_scan = True
        with patch("tests.private_support.CleanScanner.scan") as scanner:
            with self.assertRaises(service.Conflict):
                private_storage.scan(blob, "fixture")
            scanner.assert_not_called()
        blob.refresh_from_db()
        self.assertNotEqual(blob.state, "clean")

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_batch_rollback_removes_nonlocal_orphans_but_keeps_committed_objects(self):
        with private_storage.write_batch():
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    abandoned = self.store()
                    raise RuntimeError("rollback")
        self.assertFalse(MemoryStorage.objects)
        self.assertFalse(models.PrivateBlob.objects.filter(pk=abandoned.pk).exists())
        with private_storage.write_batch():
            committed = self.store()
        self.assertIn(committed.object_key, MemoryStorage.objects)

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_failed_metadata_insert_cleans_created_object(self):
        with patch.object(models.PrivateBlob, "save", side_effect=RuntimeError("database unavailable")):
            with self.assertRaises(RuntimeError):
                self.store()
        self.assertFalse(MemoryStorage.objects)

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_delete_requires_purge_integrity_and_durable_callback(self):
        blob = self.store()
        with self.assertRaises(service.Conflict):
            private_storage.remove(blob, blob.workspace)
        blob.state = "purging"
        blob.save(update_fields=["state"])
        def journal():
            self.assertIn(blob.object_key, MemoryStorage.objects)
            MemoryStorage.events.append("journal")
        self.assertTrue(private_storage.remove(blob, blob.workspace, journal))
        self.assertLess(MemoryStorage.events.index("journal"), MemoryStorage.events.index("delete"))
        self.assertFalse(private_storage.remove(blob, blob.workspace))
        with self.assertRaises(service.Conflict):
            private_storage.read(blob, blob.workspace)

    @override_settings(PRIVATE_STORAGE_DEFAULT="fixture")
    def test_delete_does_not_run_on_journal_failure_corruption_or_outage(self):
        blob = self.store()
        blob.state = "purging"
        blob.save(update_fields=["state"])
        with self.assertRaises(RuntimeError):
            private_storage.remove(blob, blob.workspace, lambda: (_ for _ in ()).throw(RuntimeError("journal")))
        with patch.object(MemoryStorage, "exists", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                private_storage.remove(blob, blob.workspace)
        MemoryStorage.objects[blob.object_key] = b"changed"
        with self.assertRaises(service.Conflict):
            private_storage.remove(blob, blob.workspace)
        self.assertNotIn("delete", MemoryStorage.events)

    def test_unknown_backend_and_invalid_keys_never_fall_back(self):
        blob = self.store(purpose="audit_pack")
        blob.storage_backend = "removed"
        with self.assertRaises(service.Conflict):
            private_storage.read(blob, blob.workspace)
        blob.storage_backend = "fixture"
        blob.object_key = "../other"
        with self.assertRaises(service.Conflict):
            private_storage.read(blob, blob.workspace)
        self.assertNotIn("read", MemoryStorage.events)

    def test_local_exclusive_creation_and_size_integrity(self):
        blob = self.store()
        with self.assertRaises(FileExistsError):
            backend_for("local").create(blob, b"replacement")
        self.assertEqual(private_storage.verified_bytes(blob, blob.workspace), b"fictional evidence")
        private_storage.path_for(blob).write_bytes(b"fictional evidence extra")
        with self.assertRaises(service.Conflict):
            private_storage.verified_bytes(blob, blob.workspace)

    def test_recovery_rejects_nonlocal_configuration_and_inventory(self):
        with override_settings(PRIVATE_STORAGE_DEFAULT="fixture"):
            self.store()
            with self.assertRaises(service.Conflict):
                recovery.roots()
        from django.db import connection
        with connection.cursor() as cursor:
            with self.assertRaisesMessage(service.Conflict, "recovery_storage_backend_unsupported"):
                recovery.object_inventory(cursor, settings.PRIVATE_DOCUMENT_ROOT)

    def test_readiness_checks_all_live_backend_identities(self):
        with override_settings(PRIVATE_STORAGE_DEFAULT="fixture"):
            blob = self.store()
        self.assertTrue(monitoring.probe_storage()["ok"])
        models.PrivateBlob.objects.filter(pk=blob.pk).update(storage_backend="missing")
        self.assertFalse(monitoring.probe_storage()["ok"])

    def test_invalid_configuration_is_reported_without_storage_io(self):
        for registry in ({"local": "tests.test_storage_backends.MemoryStorage"}, {"local": "builtins.dict"}, {}):
            with override_settings(PRIVATE_STORAGE_BACKENDS=registry):
                self.assertEqual(storage_checks.check_private_storage()[0].id, "backend.E030")
        self.assertEqual(storage_checks.check_private_storage(), [])
