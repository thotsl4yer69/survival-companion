#!/usr/bin/env python3
"""Provision one ESP32 signing identity and append its public key to the hub registry."""
import argparse
import ipaddress
import json
import os
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import node_identity


def provision(args):
    address = ipaddress.IPv4Address(args.server)
    if not node_identity.NODE.fullmatch(args.node_id):
        raise ValueError("Node ID must be 1 to 64 ASCII letters, digits, underscores or hyphens")
    if not args.ssid or not args.wifi_password or not 1 <= args.port <= 65535:
        raise ValueError("Supply Wi-Fi credentials and a valid server port")
    ca = args.ca.read_text(encoding="ascii")
    x509.load_pem_x509_certificate(ca.encode("ascii"))
    key = Ed25519PrivateKey.generate()
    values = {"BLACKBOX_WIFI_SSID":args.ssid, "BLACKBOX_WIFI_PASSWORD":args.wifi_password,
              "BLACKBOX_SERVER_URL":f"https://{address}:{args.port}/api/telemetry",
              "BLACKBOX_CA":ca, "BLACKBOX_NODE_ID":args.node_id, "BLACKBOX_LAN_CLOCK":str(address),
              "BLACKBOX_SEED_HEX":key.private_bytes_raw().hex()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    fd = os.open(args.output,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as out:
            out.write("#pragma once\n")
            for name, value in values.items():
                out.write(f"#define {name} {json.dumps(value)}\n")
            out.flush()
            os.fsync(out.fileno())
        node_identity.enroll(args.registry,args.node_id,key.public_key().public_bytes_raw())
    except Exception:
        args.output.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("ssid","wifi-password","server","node-id"):
        parser.add_argument("--"+flag,required=True)
    parser.add_argument("--port",type=int,default=8766)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--registry",required=True,type=Path)
    parser.add_argument("--ca",required=True,type=Path)
    args = parser.parse_args()
    try:
        provision(args)
    except (ValueError,OSError) as err:
        parser.error(str(err))
    print(f"Enrolled {args.node_id}. Protect {args.output} as a private key.")


if __name__ == "__main__":
    main()
