"""Business fixtures explicitly represent an already authenticated, recent session."""
from backend import security


def login(client,user):
    client.force_login(user)
    class Request:
        pass
    request=Request()
    request.session=client.session
    security.mark_recent(request,user)
    request.session.save()
