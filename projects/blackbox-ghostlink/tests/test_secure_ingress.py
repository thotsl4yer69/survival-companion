"""End-to-end signed telemetry over real TLS and persistent local databases."""
import http.client
import ipaddress
import json
import ssl
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import node_identity


class SecureIngress(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.registry = root / 'nodes.sqlite3'
        self.keys = {node: ed25519.Ed25519PrivateKey.generate() for node in ('node-A', 'node-B')}
        for node, key in self.keys.items():
            node_identity.enroll(self.registry, node, key.public_key().public_bytes_raw())
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'test hub')])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(123).not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]), False)
                .sign(key, hashes.SHA256()))
        pem = root / 'hub.pem'
        priv = root / 'hub.key'
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        priv.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
        self.client = ssl.create_default_context(cafile=str(pem))
        self.app = app.Blackbox(root/'app.db', node_registry=self.registry)
        self.server = app.Server(('127.0.0.1',0), self.app, tls=app.server_tls(str(pem),str(priv)))
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def post(self, node, seq, signer=None, values=None):
        raw = json.dumps({'node_id':node,'seq':seq,'values':values or {'voltage':12.1}}).encode()
        sig = self.keys[signer or node].sign(node_identity.DOMAIN+raw).hex()
        client = http.client.HTTPSConnection(*self.server.server_address, context=self.client, timeout=5)
        try:
            client.request('POST', '/api/telemetry', raw, {'Content-Type':'application/json','X-Node-Signature':sig})
            res = client.getresponse()
            res.read()
            return res.status
        finally:
            client.close()

    def test_independent_keys_and_replay(self):
        self.assertEqual(self.post('node-A',1),201)
        self.assertEqual(self.post('node-B',1),201)
        self.assertEqual(self.post('node-A',2),201)
        self.assertEqual(self.post('node-A',2),401)
        self.assertEqual(self.post('node-A',3,'node-B'),401)
        self.assertEqual(self.post('node-A',3,values={'bad':'abc'}),400)
        self.assertEqual(self.post('node-A',3),201)
        self.assertEqual(len(self.app.store.query('SELECT * FROM telemetry')),4)

    def test_reenrollment_does_not_replace_original(self):
        with self.assertRaises(ValueError):
            node_identity.enroll(self.registry,'node-A',self.keys['node-B'].public_key().public_bytes_raw())
        self.assertEqual(self.post('node-A',1),201)

