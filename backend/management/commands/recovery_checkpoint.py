from backend.recovery_commands import RecoveryCommand


class Command(RecoveryCommand):
    help = "Initialise/validate the independent recovery journal and seed existing protective decisions."
    action = "recovery_checkpoint"
