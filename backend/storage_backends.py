"""Internal byte-storage adapters. Authorization and lifecycle gates live above these."""
from abc import ABC, abstractmethod
from contextlib import contextmanager
import os
import re
import shutil
import stat
import tempfile

from django.conf import settings
from django.utils.module_loading import import_string

class PrivateStorageBackend(ABC):
    @abstractmethod
    def create(self, blob, data):
        """Exclusively create an immutable object; never replace an existing key."""

    @abstractmethod
    def read(self, blob):
        """Read at most blob.size + 1 bytes; callers verify length and SHA-256."""

    @abstractmethod
    def exists(self, blob):
        """Return False only for a missing object; outages must raise."""

    @abstractmethod
    def delete(self, blob):
        """Idempotently remove exactly one object. No recursive deletion."""

    @abstractmethod
    def scan_file(self, blob):
        """Context manager yielding a private file for scanning; clean up on all exits."""

    @abstractmethod
    def health(self):
        """Probe write/read/delete availability without reading customer objects."""

    def local_path(self, blob):
        from .service import Conflict
        raise Conflict("Private storage has no local path capability")

    def snapshot_root(self):
        from .service import Conflict
        raise Conflict("Storage backend does not support coordinated local recovery")


class LocalPrivateStorage(PrivateStorageBackend):
    def snapshot_root(self):
        from . import recovery_journal as journal
        return journal.safe_root(settings.PRIVATE_DOCUMENT_ROOT)

    def local_path(self, blob):
        from . import recovery_journal as journal
        from .service import Conflict
        path = journal.child(self.snapshot_root(), blob.object_key)
        if path.exists() and not path.is_file():
            raise Conflict("Invalid private object type")
        return path

    def create(self, blob, data):
        path = self.local_path(blob)
        root = self.snapshot_root()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (root / "objects").mkdir(exist_ok=True, mode=0o700)
        path.parent.mkdir(exist_ok=True, mode=0o700)
        path = self.local_path(blob)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        # Only remove a partial file if this call actually created it.
        fd = os.open(path, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def read(self, blob):
        from .service import Conflict
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(self.local_path(blob), flags), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise Conflict("Invalid private object type")
            return handle.read(blob.size + 1)

    def exists(self, blob):
        try:
            self.local_path(blob).stat()
            return True
        except FileNotFoundError:
            return False

    def delete(self, blob):
        self.local_path(blob).unlink(missing_ok=True)

    @contextmanager
    def scan_file(self, blob):
        yield self.local_path(blob)

    def health(self):
        root = self.snapshot_root()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=root, prefix=".health-", suffix=".probe") as handle:
            handle.write(b"storage-readiness-probe")
            handle.flush()
            os.fsync(handle.fileno())
            handle.seek(0)
            if handle.read() != b"storage-readiness-probe":
                raise OSError("Storage probe failed")
        free = shutil.disk_usage(root).free
        return dict(ok=free >= settings.MONITOR_MIN_FREE_BYTES,
            code="storage_available" if free >= settings.MONITOR_MIN_FREE_BYTES else "storage_low_space", free_bytes=free)


def backend_for(identity):
    """Resolve a durable server-configured identity, never a client-supplied URL/path."""
    from .service import Conflict
    try:
        if not isinstance(identity, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", identity):
            raise ValueError("Invalid storage identity")
        path = settings.PRIVATE_STORAGE_BACKENDS[identity]
        # Existing local keys cannot be reinterpreted by configuring another adapter.
        if identity == "local" and path != "backend.storage_backends.LocalPrivateStorage":
            raise ValueError("Reserved storage identity")
        cls = import_string(path)
        if not isinstance(cls, type) or not issubclass(cls, PrivateStorageBackend):
            raise TypeError("Invalid storage adapter")
        return cls()
    except (KeyError, ImportError, AttributeError, TypeError, ValueError) as exc:
        raise Conflict("Private storage backend unavailable") from exc


def local_recovery_root():
    from .service import Conflict
    # Backup/restore is intentionally local-only until a coordinated provider adapter exists.
    if settings.PRIVATE_STORAGE_DEFAULT != "local":
        raise Conflict("Storage backend does not support coordinated local recovery")
    return backend_for("local").snapshot_root()
