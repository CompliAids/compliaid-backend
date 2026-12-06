from backend.recovery_commands import RecoveryCommand


class Command(RecoveryCommand):
    help = "Recheck prepared candidate bytes and protection-journal freshness before offline cutover."
    action = "check_restore"
