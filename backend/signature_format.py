"""Portable detached Ed25519 envelope verification. No Django or private-key custody."""
import base64
import hashlib
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')


def digest(value): return hashlib.sha256(value).hexdigest()
def b64(value): return base64.b64encode(value).decode('ascii')


def raw(value,length):
    if not isinstance(value,str) or len(value)>128: raise ValueError('Invalid canonical base64')
    try: data=base64.b64decode(value,validate=True)
    except (ValueError,TypeError): raise ValueError('Invalid canonical base64') from None
    if len(data)!=length or b64(data)!=value: raise ValueError('Invalid key or signature length')
    return data


def proof(public_key,signature,message):
    try: Ed25519PublicKey.from_public_bytes(raw(public_key,32)).verify(raw(signature,64),message)
    except InvalidSignature: raise ValueError('Signature verification failed') from None


def envelope(payload,public_key,signature):
    value=dict(payload=payload,public_key=public_key,signature=signature)
    return dict(value,sha256=digest(encoded(value)))


def verify(value):
    if not isinstance(value,dict) or set(value)!={'payload','public_key','signature','sha256'}: raise ValueError('Invalid signature envelope')
    p=value['payload']
    if not isinstance(p,dict) or p.get('schema')!='compliaid-signature/1' or p.get('algorithm')!='Ed25519' or p.get('purpose') not in ('internal','counter'):
        raise ValueError('Invalid signature domain')
    if p.get('key_fingerprint')!=digest(raw(value['public_key'],32)): raise ValueError('Signing key fingerprint differs')
    if envelope(p,value['public_key'],value['signature'])!=value: raise ValueError('Envelope digest differs')
    proof(value['public_key'],value['signature'],encoded(p))
    return True


def verify_package(package,trusted_fingerprints,archive_bytes):
    """Trust anchors must come from outside the untrusted downloaded package."""
    if not trusted_fingerprints: raise ValueError('Supply independently trusted signer key fingerprints')
    if not isinstance(package,dict): raise ValueError('Invalid signed package')
    rows=package.get('signatures')
    if package.get('schema')!='signed-audit-pack/1' or not isinstance(rows,list) or not 1<=len(rows)<=101:
        raise ValueError('Invalid signed package')
    if any(not isinstance(r,dict) or not isinstance(r.get('sha256'),str) for r in rows): raise ValueError('Invalid signature records')
    if len({r['sha256'] for r in rows})!=len(rows): raise ValueError('Duplicate signatures')
    for row in rows:
        verify(row)
        if row['payload']['key_fingerprint'] not in trusted_fingerprints: raise ValueError('Untrusted signer key')
        if row['payload']['archive_sha256']!=digest(archive_bytes): raise ValueError('Audit archive digest differs')
        if row['payload']['archive_size']!=len(archive_bytes): raise ValueError('Audit archive size differs')
    parents=[r for r in rows if r['payload']['purpose']=='internal']
    if len(parents)!=1: raise ValueError('Exactly one internal signature required')
    parent=parents[0]
    if parent['payload'].get('parent_signature_sha256') is not None: raise ValueError('Invalid internal parent')
    for row in rows:
        if row is parent: continue
        p=row['payload']; root=parent['payload']
        if p.get('parent_signature_sha256')!=parent['sha256'] or any(p.get(k)!=root.get(k) for k in ('report_id','workspace_id','snapshot_sha256','archive_id','archive_sha256','archive_size','manifest_sha256')):
            raise ValueError('Countersignature chain differs')
        if p['signer']['user_id']==root['signer']['user_id']: raise ValueError('Counter signer must differ')
    return dict(cryptographic_valid=True,signature_count=len(rows),countersignatures=len(rows)-1,
        report_id=parent['payload']['report_id'],workspace_id=parent['payload']['workspace_id'],archive_sha256=digest(archive_bytes),
        signer_fingerprints=sorted({r['payload']['key_fingerprint'] for r in rows}),
        limitations='Key trust, identity/accreditation, current revocations and legal acceptance require independent checking')
