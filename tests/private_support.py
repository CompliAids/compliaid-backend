"""Explicit test-only scanner and isolated storage; never enabled by runtime settings."""
from pathlib import Path
import tempfile
from django.test import override_settings
from backend import private_storage


class CleanScanner:
    name = "fixture-clean-scanner"

    def scan(self, path):
        return "clean"

    def health(self):
        return True


class PrivateStorageTestMixin:
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="private-test-", dir=Path(__file__).resolve().parents[1]/"var")
        self.addCleanup(directory.cleanup)
        settings = override_settings(PRIVATE_DOCUMENT_ROOT=str(Path(directory.name)/"documents"),
            RECOVERY_JOURNAL_ROOT=str(Path(directory.name)/"journal"),
            RECOVERY_BACKUP_ROOT=str(Path(directory.name)/"backups"),
            RECOVERY_RESTORE_ROOT=str(Path(directory.name)/"restores"),
            DOCUMENT_SCANNER="tests.private_support.CleanScanner")
        settings.enable()
        self.addCleanup(settings.disable)
        super().setUp()


def evidence_path(eid):
    from backend import models
    return private_storage.path_for(models.Evidence.objects.select_related("blob").get(pk=eid).blob)


def pack_path():
    from backend import models
    return private_storage.path_for(models.AuditPack.objects.select_related("blob").get().blob)
