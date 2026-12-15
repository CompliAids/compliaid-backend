from django.conf import settings
from django.core.checks import Error, register

from .storage_backends import backend_for
from .service import Conflict


@register()
def check_private_storage(app_configs=None, **kwargs):
    try:
        if not isinstance(settings.PRIVATE_STORAGE_BACKENDS, dict):
            raise Conflict("Invalid storage configuration")
        for identity in {"local", settings.PRIVATE_STORAGE_DEFAULT, *settings.PRIVATE_STORAGE_BACKENDS}:
            backend_for(identity)
    except (Conflict, TypeError, AttributeError):
        return [Error("Invalid private-storage adapter configuration.", id="backend.E030")]
    return []
