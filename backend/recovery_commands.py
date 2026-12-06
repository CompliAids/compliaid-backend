"""Shared safe output for trusted operator commands, with no web restore/cutover endpoint."""
import getpass
import json
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from . import recovery
from . import recovery_journal as journal


class RecoveryCommand(BaseCommand):
    action = ""

    def add_arguments(self, parser):
        if self.action in ("check_backup", "prepare_restore", "check_restore"):
            parser.add_argument("id", type=UUID)
        if self.action in ("backup_platform", "prepare_restore"):
            parser.add_argument("--reason", required=True)

    def handle(self, **options):
        try:
            actor = "operator:"+getpass.getuser()
            if self.action == "backup_platform":
                row = recovery.backup_platform(options["reason"], actor)
                output = dict(id=str(row.pk), status=row.status, objects=row.object_count,
                    manifest_sha256=row.manifest_sha256, directory=str(recovery.folder("RECOVERY_BACKUP_ROOT",row.pk)))
            elif self.action in ("check_backup", "prepare_restore"):
                prepare = self.action == "prepare_restore"
                row = recovery.check_backup(options["id"], prepare=prepare,
                    reason=options.get("reason","Operator integrity check"),actor=actor)
                output = dict(id=str(row.pk),status=row.status,report=row.report)
                if prepare: output["directory"] = str(recovery.folder("RECOVERY_RESTORE_ROOT",row.pk))
            elif self.action == "check_restore":
                output = recovery.check_restore(options["id"])
            else:
                recovery.roots()
                output = journal.initialise()
            self.stdout.write(json.dumps(output))
        except Exception as exc:
            # Do not print private file contents, connection strings or raw OS exception paths.
            raise CommandError(recovery.error_code(exc)) from None
