from backend.recovery_commands import RecoveryCommand


class Command(RecoveryCommand):
    help = "Verify backup hashes, database integrity, object scope and independent recovery journal."
    action = "check_backup"
