from backend.recovery_commands import RecoveryCommand


class Command(RecoveryCommand):
    help = "Restore an isolated candidate and reconcile deletions/closure; never replace live data."
    action = "prepare_restore"
