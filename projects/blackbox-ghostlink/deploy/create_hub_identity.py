#!/usr/bin/env python3
"""Create a private TLS identity for the telemetry listener at a fixed local IP."""
import argparse
import ipaddress
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def create(directory, address):
    ip = ipaddress.ip_address(address)
    now = datetime.now(timezone.utc)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'BLACKBOX telemetry CA')])

    def certificate(name, public_key):
        return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
                .public_key(public_key).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=730)))
    ca = (certificate(issuer, ca_key.public_key()).add_extension(x509.BasicConstraints(ca=True,path_length=0),
          critical=True).sign(ca_key,hashes.SHA256()))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,str(ip))])
    leaf = (certificate(subject,key.public_key()).add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]),False)
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
            .sign(ca_key,hashes.SHA256()))
    directory.mkdir(mode=0o700,parents=True,exist_ok=False)
    pem = serialization.Encoding.PEM
    with os.fdopen(os.open(directory/'hub.key',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as stream:
        stream.write(key.private_bytes(pem,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (directory/'ca.crt').write_bytes(ca.public_bytes(pem))
    (directory/'hub.crt').write_bytes(leaf.public_bytes(pem))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('address',type=ipaddress.IPv4Address)
    args = parser.parse_args()
    create(args.directory,args.address)

