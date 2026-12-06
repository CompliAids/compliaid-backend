from backend.recovery_commands import RecoveryCommand


class Command(RecoveryCommand):
    help = "Create a coordinated SQLite and private-file backup with a protection checkpoint."
    action = "backup_platform"
