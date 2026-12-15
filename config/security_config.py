"""Fail-closed parsing of operator-supplied proxy and browser-origin configuration."""
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit


def trusted_networks(raw, enabled):
    try:
        networks = tuple(ip_network(value.strip()) for value in raw.split(',') if value.strip())
    except ValueError:
        raise RuntimeError('COMPLIANCE_TRUSTED_PROXIES must contain proxy IPs or canonical CIDRs.') from None
    if any(network.prefixlen == 0 for network in networks):
        raise RuntimeError('Trusting every address as a proxy is prohibited.')
    if enabled and not networks:
        raise RuntimeError('Proxy mode requires COMPLIANCE_TRUSTED_PROXIES.')
    if networks and not enabled:
        raise RuntimeError('Set COMPLIANCE_PROXY_ENABLED=1 to use trusted proxies.')
    return tuple(str(network) for network in networks)


def csrf_origins(raw, production):
    origins = [value.strip() for value in raw.split(',') if value.strip()]
    for origin in origins:
        try:
            parsed = urlsplit(origin)
            valid = (parsed.scheme in ({'https'} if production else {'http','https'}) and
                     parsed.hostname and parsed.port != 0 and not parsed.username and not parsed.password and
                     not parsed.path and not parsed.query and not parsed.fragment and '*' not in origin)
        except ValueError:
            valid = False
        if not valid:
            raise RuntimeError('DJANGO_CSRF_TRUSTED_ORIGINS must contain explicit browser origins; production requires HTTPS.')
    return origins


def bounded_integer(name, raw, maximum):
    try:
        value=int(raw)
        if not 1 <= value <= maximum: raise ValueError()
    except (ValueError, TypeError):
        raise RuntimeError(f'{name} must be an integer from 1 to {maximum}.') from None
    return value


def clamd_endpoint(host, path):
    host='127.0.0.1' if host=='localhost' else host
    try:
        if not ip_address(host).is_loopback: raise ValueError()
        if path and (not Path(path).is_absolute() or '\x00' in path): raise ValueError()
    except ValueError:
        raise RuntimeError('Clamd requires a loopback IP or an absolute local socket path.') from None
    return host,path
