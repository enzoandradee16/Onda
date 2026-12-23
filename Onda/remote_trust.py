"""Remember explicitly authorized remote devices through the Windows credential store."""

import hmac
import json
import re
import secrets
import time

from credentials import CredentialError, CredentialStore


def trust_id(value):
    return isinstance(value, str) and re.fullmatch(r'[a-f0-9]{32}', value) is not None


def reconnect_proof(key, role, pc, device, client, server):
    message = ':'.join(('onda-remote-v1', role, pc, device, client, server))
    return hmac.digest(bytes.fromhex(key), message.encode('ascii'), 'sha256').hex()


class RemoteTrust:
    def __init__(self, path):
        self.store = CredentialStore(path)
        try:
            record = self.store.load()
            keys = json.loads(record[1]) if record and record[0] == 'remote-devices' else {}
            self.keys = {
                key: value for key, value in keys.items()
                if trust_id(key) and isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value)
            }
        except (CredentialError, ValueError, AttributeError):
            self.keys = {}
        self.challenges = {}

    def remember(self, device):
        if not trust_id(device):
            return ''
        key = secrets.token_hex(32)
        updated = {identity: secret for identity, secret in self.keys.items() if identity != device}
        updated[device] = key
        updated = dict(list(updated.items())[-8:])
        self.store.save('remote-devices', json.dumps(updated))
        self.keys = updated
        return key

    def challenge(self, pc, device, client, address):
        key = self.keys.get(device) if trust_id(device) else None
        if not key or not trust_id(client):
            return None
        now = time.monotonic()
        self.challenges = {nonce: entry for nonce, entry in self.challenges.items() if entry[-1] > now}
        if len(self.challenges) >= 32:
            return None
        server = secrets.token_hex(16)
        self.challenges[server] = (device, client, address, now + 15)
        return {'nonce': server, 'proof': reconnect_proof(key, 'server', pc, device, client, server)}

    def verify(self, pc, device, server, proof, address):
        if not trust_id(server) or not trust_id(device) or not isinstance(proof, str):
            return False
        entry = self.challenges.get(server)
        key = self.keys.get(device)
        if not entry or not key or entry[0] != device or entry[2] != address or entry[-1] < time.monotonic():
            return False
        self.challenges.pop(server)
        expected = reconnect_proof(key, 'client', pc, device, entry[1], server)
        return hmac.compare_digest(proof.encode(), expected.encode())
