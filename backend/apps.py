from django.apps import AppConfig


class BackendConfig(AppConfig):
    name = "backend"
    default_auto_field = "django.db.models.AutoField"

    def ready(self):
        from . import storage_checks  # noqa: F401
