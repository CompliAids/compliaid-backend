"""Trust forwarding metadata only from configured immediate proxy peers."""
from ipaddress import ip_address, ip_network
from django.conf import settings
from django.http import JsonResponse


def address(value):
    parsed = ip_address(value)
    return parsed.ipv4_mapped if getattr(parsed, 'ipv4_mapped', None) else parsed


def client_ip(request):
    # Never overwrite REMOTE_ADDR: local-development gates must see the actual peer.
    return getattr(request, 'client_ip', request.META.get('REMOTE_ADDR', ''))


class TrustedProxyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.networks = tuple(ip_network(value) for value in settings.TRUSTED_PROXY_NETWORKS)

    def trusted(self, ip):
        return any(ip in network for network in self.networks)

    def __call__(self, request):
        forwarded_for = request.META.pop('HTTP_X_FORWARDED_FOR', '')
        proto = request.META.pop('HTTP_X_FORWARDED_PROTO', '')
        request.META.pop('HTTP_X_FORWARDED_HOST', None)
        request.META.pop('HTTP_FORWARDED', None)
        request.client_ip = request.META.get('REMOTE_ADDR', '')
        request.trusted_proxy = False
        try:
            peer = address(request.client_ip)
        except ValueError:
            peer = None
        if settings.TRUSTED_PROXY_ENABLED and peer is not None and self.trusted(peer):
            # The edge must replace proto and append/replace XFF using the actual peer.
            # Do not accept Django's first-value handling of comma-separated proto headers.
            if proto not in ('http', 'https') or not forwarded_for or len(forwarded_for) > 4096:
                return JsonResponse({'error':'Invalid trusted-proxy metadata.'}, status=400)
            try:
                hops = forwarded_for.split(',')
                if len(hops) > 32: raise ValueError()
                hops = [address(value.strip()) for value in hops]
                selected = next(ip for ip in reversed(hops) if not self.trusted(ip))
            except (ValueError, StopIteration):
                return JsonResponse({'error':'Invalid trusted-proxy metadata.'}, status=400)
            request.client_ip = str(selected)
            request.trusted_proxy = True
            request.META['HTTP_X_FORWARDED_PROTO'] = proto
        return self.get_response(request)
