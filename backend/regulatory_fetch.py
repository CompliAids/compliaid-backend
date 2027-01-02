"""Isolated official-source network worker; never imports Django or executes fetched content."""
import hashlib
import http.client
from ipaddress import ip_address
import socket
import ssl
import time
import sys
import json
from urllib.parse import urlsplit
HOSTS={"ndpc.gov.ng","www.ndpc.gov.ng","cbn.gov.ng","www.cbn.gov.ng","nfiu.gov.ng","www.nfiu.gov.ng","fintrac-canafe.canada.ca","www.fintrac-canafe.canada.ca"}
LIMIT=5*1024*1024


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Resolve once, validate every answer and connect to that numeric result. No DNS rebinding gap.
        addresses=socket.getaddrinfo(self.host,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ip_address(a[4][0]).is_global for a in addresses): raise OSError('non_public_source')
        self.sock=socket.create_connection((addresses[0][4][0],443),timeout=self.timeout)
        self.sock=self._context.wrap_socket(self.sock,server_hostname=self.host)


def fetch_raw(url):
    u=urlsplit(url);deadline=time.monotonic()+20
    if u.scheme!="https" or u.hostname not in HOSTS or u.port not in (None,443) or u.username or u.password or u.query or u.fragment or not u.path.startswith("/"): raise ValueError("invalid_source")
    connection=PublicHTTPS(u.hostname,timeout=10,context=ssl.create_default_context())
    try:
        connection.request('GET',u.path,headers={'Accept-Encoding':'identity','User-Agent':'CompliAid-source-monitor/1'})
        response=connection.getresponse()
        # Redirects require a separate explicit watch. Never follow to an unvalidated host/path.
        if response.status!=200 or response.getheader('Content-Encoding','identity').lower()!='identity': raise OSError('unsupported_response')
        content_type=response.getheader('Content-Type','').split(';')[0].lower()
        if content_type not in ('application/pdf','text/html','text/plain','application/octet-stream'): raise OSError('unsupported_content')
        declared=response.getheader('Content-Length')
        expected=None
        if declared is not None:
            try: expected=int(declared)
            except (TypeError,ValueError): raise OSError('invalid_length') from None
            if not 1<=expected<=LIMIT: raise OSError('source_too_large')
        digest=hashlib.sha256();size=0
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0: raise TimeoutError()
            if connection.sock: connection.sock.settimeout(min(5,remaining))
            chunk=response.read(65536)
            if not chunk: break
            size+=len(chunk)
            if size>LIMIT: raise OSError('source_too_large')
            digest.update(chunk)
        if not size or expected is not None and expected!=size: raise OSError('incomplete_source')
        return digest.hexdigest(),size
    finally: connection.close()


if __name__=="__main__":
    try:
        sha,size=fetch_raw(sys.argv[1])
        print(json.dumps(dict(sha256=sha,size=size)))
    except Exception:
        sys.exit(1)
