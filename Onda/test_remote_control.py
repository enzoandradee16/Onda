"""Real loopback protocol tests; no audio or access to personal preferences."""

import http.client
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import quote
from remote_control import RemoteServer, local_address
from remote_trust import RemoteTrust, reconnect_proof


class RemoteControlTests(unittest.TestCase):
    def setUp(self):
        self.server = RemoteServer('127.0.0.1')
        self.server.start()
        self.addCleanup(self.server.close)
        self.token = ''

    def request(self, path, body=None, headers=None, *, raw=False):
        connection = http.client.HTTPConnection(
            '127.0.0.1', self.server.port, timeout=3
        )
        try:
            actual = {'Content-Type': 'application/json'}
            if self.token:
                actual['Authorization'] = 'Bearer ' + self.token
            actual.update(headers or {})
            connection.request(
                'GET' if body is None else 'POST',
                path,
                body if body is None or isinstance(body, bytes) else json.dumps(body),
                actual,
            )
            response = connection.getresponse()
            data = response.read()
            return response.status, data if raw else json.loads(data)
        finally:
            connection.close()

    def pair(self):
        status, result = self.request('/v1/pair', {'code': self.server.code})
        self.assertEqual(status, 200)
        self.token = result['token']

    def test_local_handoff_returns_file_identity_without_the_pc_path(self):
        self.pair()
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'Faixa.wav'
            audio = b'local audio fixture'
            file.write_bytes(audio)
            self.server.update_transfer(dict(track_id='track', _local_path=str(file)))
            status, reply = self.request('/v1/transfer')
            self.assertEqual(status, 200)
            self.assertEqual(reply, {'track_id': 'track', 'local_file': {
                'name': file.name, 'size': len(audio), 'id': hashlib.sha256(audio).hexdigest(),
            }})
            file.unlink()
            self.assertEqual(self.request('/v1/transfer')[0], 404)

    def test_local_handoff_upload_queues_only_the_server_owned_file(self):
        identity = 'a' * 32
        upload = f'/v1/handoff/upload?id={identity}&name=Faixa.wav'
        audio = b'local audio fixture'
        headers = {'Content-Type': 'application/octet-stream'}
        with tempfile.TemporaryDirectory() as folder:
            self.server.playback_imports = Path(folder)
            self.assertEqual(self.request(upload, audio, headers)[0], 401)
            self.pair()
            self.server.update({'track_id': 'current'})
            self.assertEqual(self.request(upload.replace('Faixa.wav', '..%2Fthen.wav'), audio, headers)[0], 400)
            self.assertEqual(self.request('/v1/command', {
                'command': 'handoff_local', 'value': {'id': identity, 'path': 'C:/private.wav'},
            })[0], 400)
            self.assertEqual(self.request(upload, audio, headers)[0], 201)
            self.assertEqual(self.request(upload, audio, headers)[0], 409)
            self.assertEqual(self.server.commands.get_nowait(), ('handoff_local', {
                'id': identity, 'origin': 'current',
            }))
            self.assertIsNone(self.server.take_playback_upload('b' * 32))
            received = self.server.take_playback_upload(identity)
            self.assertEqual(received.parent.parent, Path(folder))
            self.assertEqual(received.name, 'Faixa.wav')
            self.assertEqual(received.read_bytes(), audio)
            self.assertIsNone(self.server.take_playback_upload(identity))

    @unittest.skipUnless(os.name == 'nt', 'Windows user credential storage')
    def test_known_device_reconnects_after_server_restart_without_pairing(self):
        device = 'd' * 32
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / 'trust.dpapi'
            self.server.trust = RemoteTrust(filename)
            status, paired = self.request('/v1/pair', {'code': self.server.code, 'remember': device})
            self.assertEqual(status, 200)
            key = paired['remember_key']
            self.assertNotIn(key.encode(), filename.read_bytes())
            approval_device = 'c' * 32
            self.token = 'e' * 32
            self.assertEqual(self.request('/v1/share', {
                'action': 'connect', 'name': 'Android', 'remember': approval_device,
            })[0], 200)
            with self.server.lock:
                self.server.library_sharing.connection['state'] = 'accepted'
            approved = self.request('/v1/share', {'action': 'connection'})[1]['connection']
            self.assertEqual(RemoteTrust(filename).keys[approval_device], approved['remember_key'])
            self.assertNotEqual(approved['remember_key'], key)
            self.token = ''

            restarted = RemoteServer('127.0.0.1', device_id=self.server.device_id, trust=RemoteTrust(filename))
            restarted.start()
            original = self.server
            self.server = restarted
            try:
                client = 'a' * 32
                body = {'stage': 'challenge', 'device': device, 'nonce': client}
                self.assertEqual(self.request('/v1/reconnect', dict(body, device='b' * 32))[0], 401)
                status, challenge = self.request('/v1/reconnect', body)
                self.assertEqual(status, 200)
                nonce = challenge['nonce']
                self.assertEqual(challenge['proof'], reconnect_proof(key, 'server', restarted.device_id, device, client, nonce))
                proof = reconnect_proof(key, 'client', restarted.device_id, device, client, nonce)
                verification = {'stage': 'verify', 'device': device, 'nonce': nonce, 'proof': proof}
                status, resumed = self.request('/v1/reconnect', verification)
                self.assertEqual(status, 200)
                self.assertNotEqual(resumed['token'], paired['token'])
                self.assertEqual(self.request('/v1/reconnect', verification)[0], 401)
                self.token = resumed['token']
                self.assertEqual(self.request('/v1/state')[0], 200)
            finally:
                self.server = original
                restarted.close()

    def test_upload_requires_an_accepted_offer_and_preserves_existing_file(self):
        endpoint = '/v1/library/upload?name='
        name = 'Canção 1.wav'
        payload = b'fake audio for the file transfer'
        self.token = 'a' * 32
        self.assertEqual(self.request(endpoint + quote(name), payload)[0], 403)
        self.assertEqual(self.request('/v1/state')[0], 401)
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            self.server.library_destination = directory
            for content in (payload, b'second'):
                status, offer = self.request('/v1/share', {'action': 'offer', 'name': 'Android', 'filename': name})
                self.assertEqual(status, 200)
                request_id = offer['upload']['id']
                address = endpoint + quote(name) + '&offer=' + request_id
                self.assertEqual(self.request(address, content)[0], 403)
                with self.server.lock:
                    self.server.library_sharing.incoming['state'] = 'accepted'
                self.assertEqual(self.request(endpoint + quote('../outside.wav') + '&offer=' + request_id, content)[0], 403)
                self.assertEqual(self.request(address, content)[0], 201)
                self.assertEqual(self.request(address, content)[0], 403)
            self.assertEqual(self.server.library_receive_status, 'Recebido')
            self.assertEqual((directory / name).read_bytes(), payload)
            self.assertEqual((directory / 'Canção 1 (2).wav').read_bytes(), b'second')
            self.assertFalse(list(directory.glob('*.part')))

    def test_library_send_status_tracks_batch_and_read_failure(self):
        self.token = 'a' * 32
        self.assertEqual(self.request('/v1/share', {'action': 'poll', 'name': 'Android'})[0], 200)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'faixa.wav'
            path.write_bytes(b'audio')
            stat = path.stat()
            entry = (path, stat.st_size, stat.st_mtime_ns)
            with self.server.lock:
                self.server.library_files = {'first': entry, 'second': entry}
                self.server.library_offer_id = 'batch'
                self.server.library_sharing.target = self.token
                self.server.library_sharing.outgoing_deadline = time.monotonic() + 120
            endpoint = '/v1/library/file?id='
            self.assertEqual(self.request('/v1/library')[0], 403)
            self.assertEqual(self.request(endpoint + 'first')[0], 403)
            self.assertEqual(self.request('/v1/share', {'action': 'accept', 'id': 'other'})[0], 400)
            self.assertEqual(self.request('/v1/share', {'action': 'accept', 'id': 'batch'})[0], 200)
            self.assertEqual(self.request(endpoint + 'first', headers={'Authorization': 'Bearer ' + 'b' * 32})[0], 403)
            self.assertEqual(self.request(endpoint + 'first', raw=True), (200, b'audio'))
            self.assertEqual(self.server.library_send_status, 'Enviando')
            self.assertEqual(self.request(endpoint + 'second', raw=True), (200, b'audio'))
            self.assertEqual(self.server.library_send_status, 'Enviado')
            path.unlink()
            self.assertEqual(self.request(endpoint + 'second')[0], 404)
            self.assertEqual(self.server.library_send_status, 'Falha no envio')

    def test_expired_and_declined_offers_never_allow_download(self):
        self.token = 'c' * 32
        self.assertEqual(self.request('/v1/share', {'action': 'poll'})[0], 200)
        share = self.server.library_sharing
        self.server.library_offer_id = 'batch'
        share.target = self.token
        share.outgoing_deadline = time.monotonic() - 1
        self.assertEqual(self.request('/v1/share', {'action': 'accept', 'id': 'batch'})[0], 400)
        share.outgoing_deadline = time.monotonic() + 120
        self.assertEqual(self.request('/v1/share', {'action': 'decline', 'id': 'batch'})[0], 200)
        self.assertEqual(self.request('/v1/library')[0], 403)

    def test_remote_connection_token_is_released_only_to_the_approved_request(self):
        self.token = 'a' * 32
        status, response = self.request('/v1/share', {'action': 'connect', 'name': 'Android'})
        self.assertEqual(status, 200)
        self.assertEqual(response['connection']['state'], 'waiting')
        self.assertNotIn('token', response['connection'])
        self.assertEqual(self.request('/v1/state')[0], 401)

        with self.server.lock:
            self.server.library_sharing.connection['state'] = 'accepted'
            self.server.paired = True
        self.token = 'b' * 32
        self.assertNotIn('connection', self.request('/v1/share', {'action': 'connection'})[1])
        self.token = 'a' * 32
        self.assertNotIn('connection', self.request('/v1/share', {'action': 'poll'})[1])
        status, response = self.request('/v1/share', {'action': 'connection'})
        self.assertEqual(status, 200)
        self.assertEqual(response['connection']['state'], 'accepted')
        self.token = response['connection']['token']
        self.assertEqual(self.request('/v1/state')[0], 200)

    def test_lyrics_require_pairing_and_publish_a_detached_document(self):
        self.assertEqual(self.request('/v1/lyrics')[0], 401)
        self.pair()
        document = dict(
            track_id='song', revision='one', lines=[dict(time=2.5, text='君を信じて')]
        )
        self.server.update_lyrics(document)
        document['lines'].clear()
        status, received = self.request('/v1/lyrics')
        self.assertEqual(status, 200)
        self.assertEqual(received['lines'], [dict(time=2.5, text='君を信じて')])
        self.server.update_lyrics(dict(track_id='next', revision='two', lines=[]))
        self.assertEqual(self.request('/v1/lyrics')[1]['lines'], [])

    def test_active_connection_expires_without_revoking_pairing(self):
        self.assertFalse(self.server.connected)
        self.pair()
        self.assertTrue(self.server.connected)
        self.server.last_seen -= 9
        self.assertFalse(self.server.connected)
        self.assertTrue(self.server.paired)
        self.assertEqual(self.request('/v1/state')[0], 200)
        self.assertTrue(self.server.connected)
        self.server.revoke()
        self.assertFalse(self.server.connected)

    def test_state_and_commands_require_pairing(self):
        self.assertEqual(self.request('/v1/state')[0], 401)
        self.assertEqual(self.request('/v1/command', {'command': 'toggle'})[0], 401)
        self.assertTrue(self.server.commands.empty())

    def test_effects_search_and_stable_queue_moves_are_validated(self):
        self.pair()
        valid = [
            ('effects', {'speed': 85, 'reverb': 25, 'enabled': True}),
            ('jukebox', {'variation': 40, 'normal': False}),
            ('search', 'Artist song'),
            ('search_add', 'result-id'),
        ]
        for name, value in valid:
            self.assertEqual(
                self.request('/v1/command', {'command': name, 'value': value})[0], 202
            )
            self.assertEqual(self.server.commands.get_nowait(), (name, value))
        invalid = [
            ('effects', {'speed': True}),
            ('effects', {'speed': 151}),
            ('effects', {'reverb': float('nan')}),
            ('effects', {'enabled': 1}),
            ('effects', {'source': 'private.wav'}),
            ('effects', {}),
            ('jukebox', {'normal': 'false'}),
            ('jukebox', {'variation': -1}),
            ('search', ''),
            ('search', 'x' * 501),
            ('search_add', {'source': 'private.wav'}),
        ]
        for name, value in invalid:
            self.assertEqual(
                self.request('/v1/command', {'command': name, 'value': value})[0], 400
            )
        self.assertTrue(self.server.commands.empty())
        self.assertEqual(
            self.request(
                '/v1/command',
                {'command': 'queue_move_to', 'track_id': 'first', 'value': 'second'},
            )[0],
            202,
        )
        self.assertEqual(
            self.server.commands.get_nowait(),
            ('queue_move_to', {'track_id': 'first', 'value': 'second'}),
        )

    def test_playback_order_commands_validate_their_values(self):
        self.pair()
        for name, value in (('shuffle', True), ('repeat', 'Uma')):
            self.assertEqual(
                self.request('/v1/command', {'command': name, 'value': value})[0], 202
            )
            self.assertEqual(self.server.commands.get_nowait(), (name, value))
        for name, value in (
            ('shuffle', 1),
            ('shuffle', 'true'),
            ('repeat', 'invalid'),
            ('repeat', None),
        ):
            self.assertEqual(
                self.request('/v1/command', {'command': name, 'value': value})[0], 400
            )
        self.assertTrue(self.server.commands.empty())

    def test_pairing_returns_only_public_snapshot_and_queues_supported_commands(self):
        self.server.update({'protocol': 1, 'title': 'Faixa de teste', 'playing': True})
        self.pair()
        status, state = self.request('/v1/state')
        self.assertEqual(status, 200)
        self.assertEqual(state['title'], 'Faixa de teste')
        self.assertNotIn('token', state)
        for name in ('toggle', 'next', 'previous'):
            self.assertEqual(self.request('/v1/command', {'command': name})[0], 202)
            self.assertEqual(self.server.commands.get_nowait(), (name, None))
        self.assertEqual(
            self.request('/v1/command', {'command': 'volume', 'value': 23})[0], 202
        )
        self.assertEqual(self.server.commands.get_nowait(), ('volume', 23))

    def test_invalid_credentials_and_browser_origins_are_rejected(self):
        self.assertEqual(self.request('/v1/pair', {'code': 'wrong'})[0], 401)
        self.assertEqual(self.request('/v1/pair', {'code': '\u2603'})[0], 401)
        self.assertEqual(
            self.request(
                '/v1/pair',
                {'code': self.server.code},
                {'Origin': 'https://example.com'},
            )[0],
            403,
        )
        self.assertFalse(self.server.paired)

    def test_pairing_attempts_are_limited(self):
        for _ in range(5):
            self.assertEqual(self.request('/v1/pair', {'code': 'wrong'})[0], 401)
        self.assertEqual(self.request('/v1/pair', {'code': self.server.code})[0], 429)

    def test_arbitrary_operations_and_invalid_volumes_are_rejected(self):
        self.pair()
        for command in (
            {'command': 'open_file', 'path': 'anything'},
            {'command': 'volume', 'value': -1},
            {'command': 'volume', 'value': 101},
            {'command': 'volume', 'value': True},
            {'command': 'volume', 'value': 2.5},
        ):
            self.assertEqual(self.request('/v1/command', command)[0], 400)
        self.assertTrue(self.server.commands.empty())

    def test_command_queue_is_bounded(self):
        self.pair()
        for _ in range(32):
            self.server.commands.put_nowait(('toggle', None))
        self.assertEqual(self.request('/v1/command', {'command': 'next'})[0], 429)

    def test_new_sessions_reject_previous_credentials(self):
        self.pair()
        other = RemoteServer('127.0.0.1')
        other.start()
        try:
            self.assertNotEqual(self.server.token, other.token)
            connection = http.client.HTTPConnection('127.0.0.1', other.port, timeout=3)
            connection.request(
                'GET', '/v1/state', headers={'Authorization': 'Bearer ' + self.token}
            )
            self.assertEqual(connection.getresponse().status, 401)
            connection.close()
        finally:
            other.close()

    def test_only_private_ipv4_and_loopback_are_allowed(self):
        for address in ('10.1.2.3', '172.16.2.1', '192.168.0.3', '127.0.0.1'):
            self.assertTrue(local_address(address))
        for address in ('8.8.8.8', '172.32.1.1', '::1', 'invalid'):
            self.assertFalse(local_address(address))

    def test_queue_pagination_and_revisions_use_the_cached_public_rows(self):
        rows = [dict(id=str(i), title=f'Track {i}') for i in range(205)]
        self.server.update_queue(rows)
        self.pair()
        status, first = self.request('/v1/queue')
        self.assertEqual(status, 200)
        self.assertEqual(first['total'], 205)
        self.assertEqual(len(first['rows']), 100)
        status, last = self.request('/v1/queue?offset=200')
        self.assertEqual(status, 200)
        self.assertEqual(
            [row['id'] for row in last['rows']], ['200', '201', '202', '203', '204']
        )
        self.assertEqual(first['revision'], last['revision'])
        self.server.update_queue(rows[:3])
        self.assertGreater(self.request('/v1/queue')[1]['revision'], first['revision'])
        self.assertEqual(self.request('/v1/queue?offset=-1')[0], 400)

    def test_seek_and_queue_commands_validate_stable_id_and_finite_values(self):
        self.pair()
        for body in (
            {'command': 'seek', 'value': 12},
            {'command': 'seek', 'track_id': 'song', 'value': float('nan')},
            {'command': 'seek', 'track_id': 'song', 'value': float('inf')},
            {'command': 'queue_move', 'track_id': 'song', 'value': 9},
            {'command': 'queue_remove', 'track_id': ''},
        ):
            self.assertEqual(self.request('/v1/command', body)[0], 400)
        self.assertEqual(
            self.request(
                '/v1/command', {'command': 'seek', 'track_id': 'song', 'value': 12.5}
            )[0],
            202,
        )
        self.assertEqual(
            self.server.commands.get_nowait(),
            ('seek', {'track_id': 'song', 'value': 12.5}),
        )

    def test_artwork_is_authenticated_and_only_the_current_image_is_available(self):
        self.server.update_artwork('current', b'jpeg-content')
        self.assertEqual(self.request('/v1/artwork?id=current')[0], 401)
        self.pair()
        self.assertEqual(self.request('/v1/artwork?id=old')[0], 404)
        connection = http.client.HTTPConnection(
            '127.0.0.1', self.server.port, timeout=3
        )
        try:
            connection.request(
                'GET',
                '/v1/artwork?id=current',
                headers={'Authorization': 'Bearer ' + self.token},
            )
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader('Content-Type'), 'image/jpeg')
            self.assertEqual(response.read(), b'jpeg-content')
        finally:
            connection.close()

    def test_handoff_accepts_only_portable_catalog_metadata(self):
        self.pair()
        record = dict(
            title='Song',
            artists=['Artist'],
            duration_ms=180000,
            source_url='https://open.spotify.com/track/abc',
        )
        for command, value in [
            ('handoff_prepare', dict(id='abc123', record=record)),
            ('handoff_commit', dict(id='abc123', position=76.25, playing=True)),
            ('handoff_release', dict(id='abc123', track_id='current')),
            ('handoff_cancel', dict(id='abc123')),
        ]:
            self.assertEqual(
                self.request('/v1/command', dict(command=command, value=value))[0], 202
            )
            self.assertEqual(self.server.commands.get_nowait(), (command, value))
        for command, value in [
            (
                'handoff_prepare',
                dict(id='abc123', record=dict(record, source='C:/private.wav')),
            ),
            (
                'handoff_prepare',
                dict(
                    id='abc123',
                    record=dict(record, source_url='https://example.org/song'),
                ),
            ),
            ('handoff_prepare', dict(id='abc123', record=dict(record, artists=[]))),
            ('handoff_commit', dict(id='abc123', position=float('nan'), playing=True)),
            ('handoff_commit', dict(id='abc123', position=-1, playing=True)),
            ('handoff_commit', dict(id='abc123', position=10, playing=1)),
            ('handoff_release', dict(id='abc123', track_id='')),
            ('handoff_cancel', dict(id='../invalid')),
        ]:
            self.assertEqual(
                self.request('/v1/command', dict(command=command, value=value))[0], 400
            )
        self.assertTrue(self.server.commands.empty())

    def test_multilingual_handoff_can_exceed_four_kilobytes(self):
        self.pair()
        record = dict(
            title='音楽' * 200,
            artists=['歌手' * 90 for _ in range(15)],
            duration_ms=180000,
        )
        payload = dict(
            command='handoff_prepare', value=dict(id='large123', record=record)
        )
        self.assertGreater(len(json.dumps(payload).encode()), 4096)
        self.assertEqual(self.request('/v1/command', payload)[0], 202)
        self.assertEqual(
            self.server.commands.get_nowait(), ('handoff_prepare', payload['value'])
        )

    def test_confirm_and_ack_flag_are_validated(self):
        self.pair()
        self.assertEqual(
            self.request(
                '/v1/command', dict(command='handoff_complete', value=dict(id='ack123'))
            )[0],
            202,
        )
        self.assertEqual(
            self.server.commands.get_nowait(), ('handoff_complete', dict(id='ack123'))
        )
        self.assertEqual(
            self.request(
                '/v1/command',
                dict(
                    command='handoff_release',
                    value=dict(id='ack123', track_id='current', ack_required='yes'),
                ),
            )[0],
            400,
        )
