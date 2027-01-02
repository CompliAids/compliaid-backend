"""Bounded monitoring scope, shared with the isolated standard-library probe."""
import re
PORTS={21:"FTP",22:"SSH",25:"SMTP",53:"DNS over TCP",80:"HTTP",110:"POP3",143:"IMAP",389:"LDAP",443:"HTTPS",445:"SMB",465:"SMTP over TLS",587:"Mail submission",636:"LDAP over TLS",993:"IMAP over TLS",995:"POP3 over TLS",1433:"SQL Server",1521:"Oracle",2375:"Docker API",3306:"MySQL",3389:"Remote desktop",5432:"PostgreSQL",5672:"AMQP",5900:"VNC",6379:"Redis",8080:"Alternate HTTP",8443:"Alternate HTTPS",9200:"Elasticsearch",11211:"Memcached",27017:"MongoDB"}
MAX_ADDRESSES=2

def options(value):
    if not isinstance(value,dict) or set(value)-{"tcp_ports","ports_authorized","dkim_selectors","allow_get_fallback"}:
        raise ValueError("Unsupported monitoring options")
    ports=value.get("tcp_ports",[]);authorized=value.get("ports_authorized",False)
    if not isinstance(ports,list) or len(ports)>len(PORTS) or any(type(port) is not int or port not in PORTS for port in ports) or len(set(ports))!=len(ports):
        raise ValueError("Choose unique ports from the supported common-port list")
    if type(authorized) is not bool or ports and not authorized:
        raise ValueError("Explicitly authorise TCP checks for the selected ports")
    selectors=value.get("dkim_selectors",[])
    if not isinstance(selectors,list) or len(selectors)>3 or any(not isinstance(item,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}",item) for item in selectors) or len(set(selectors))!=len(selectors):
        raise ValueError("Supply up to three unique DKIM selectors, not hostnames")
    fallback=value.get("allow_get_fallback",False)
    if type(fallback) is not bool:raise ValueError("Use a boolean GET fallback setting")
    return dict(tcp_ports=sorted(ports),ports_authorized=authorized if ports else False,dkim_selectors=selectors,allow_get_fallback=fallback)
