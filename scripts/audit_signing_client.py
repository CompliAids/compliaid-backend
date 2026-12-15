"""Local signing/verification utility. No HTTP requests or Django private-key storage."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,BestAvailableEncryption,load_pem_private_key
from backend import signature_format as fmt


def write_new(path,data):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as output: output.write(data)


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    generate=sub.add_parser('generate-key');generate.add_argument('--key',type=Path,required=True)
    sign=sub.add_parser('sign');sign.add_argument('--key',type=Path,required=True);sign.add_argument('--challenge',type=Path,required=True);sign.add_argument('--output',type=Path,required=True)
    verify=sub.add_parser('verify');verify.add_argument('--package',type=Path,required=True);verify.add_argument('--archive',type=Path,required=True);verify.add_argument('--trusted-key',action='append',required=True)
    options=parser.parse_args()
    if options.action=='generate-key':
        password=getpass.getpass('New private-key passphrase (at least 12 characters): ')
        if len(password)<12 or getpass.getpass('Confirm passphrase: ')!=password: raise ValueError('Passphrase length or confirmation differs')
        key=Ed25519PrivateKey.generate();write_new(options.key,key.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,BestAvailableEncryption(password.encode())))
        public=key.public_key().public_bytes_raw();print(json.dumps(dict(public_key=fmt.b64(public),fingerprint=fmt.digest(public))))
    elif options.action=='sign':
        value=json.loads(options.challenge.read_text(encoding='utf-8-sig'));p=value['payload']
        if p.get('schema') not in ('compliaid-key-enrolment/1','compliaid-signature/1') or p.get('algorithm')!='Ed25519': raise ValueError('Unknown signing domain')
        from datetime import datetime,timezone
        if datetime.fromisoformat(p['expires_at'])<=datetime.now(timezone.utc): raise ValueError('Challenge has expired')
        data=fmt.encoded(p)
        if fmt.digest(data)!=value['payload_sha256'] or fmt.b64(data)!=value['signing_bytes_base64'] or p['challenge_id']!=value['challenge_id']: raise ValueError('Challenge bytes differ')
        # Display the full statement and exact hash scope before requiring consent.
        print(json.dumps(p,indent=2,ensure_ascii=False))
        if input('Type SIGN to sign exactly this statement: ')!='SIGN': raise ValueError('Signing cancelled')
        key=load_pem_private_key(options.key.read_bytes(),password=getpass.getpass('Private-key passphrase: ').encode())
        if not isinstance(key,Ed25519PrivateKey) or fmt.digest(key.public_key().public_bytes_raw())!=p['key_fingerprint']: raise ValueError('The selected key differs from the challenge')
        write_new(options.output,json.dumps(dict(challenge_id=value['challenge_id'],signature=fmt.b64(key.sign(data)),acknowledge_signing=True),indent=2).encode())
        print('Signature request written. Submit it through the authenticated API; no request has been sent.')
    else:
        package=json.loads(options.package.read_text(encoding='utf-8-sig'))
        print(json.dumps(fmt.verify_package(package,set(options.trusted_key),options.archive.read_bytes()),indent=2))


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,TypeError):
        print('Signing operation failed: check the input files, key, passphrase and trusted fingerprints.',file=sys.stderr);sys.exit(1)
