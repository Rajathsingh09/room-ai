import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import experiment_hardware as hw


class FakeResponse:
    status = 200
    reason = 'OK'
    headers = {}
    will_close = False

    def __init__(self, data=b'{}'):
        self.data = data

    def read(self):
        data, self.data = self.data, b''
        return data


class FakeSocket:
    def settimeout(self, _timeout):
        pass


class FakeConnection:
    def __init__(self):
        self.sock = FakeSocket()
        self.request_count = 0

    def request(self, *_args, **_kwargs):
        self.request_count += 1

    def getresponse(self):
        return FakeResponse()

    def close(self):
        self.sock = None


class FastPathTests(unittest.TestCase):
    def setUp(self):
        hw.room_audio.clear_cache()
        self.audio_settings=patch.object(hw.room_audio,'settings',return_value={'transport':'bluetooth','label':'boAt Orion'})
        self.audio_settings.start()
        self.addCleanup(self.audio_settings.stop)
    def tearDown(self):
        hw._API_KEY = None
        hw._SPEAKER = None
        hw.room_audio.clear_cache()

    def test_key_is_read_once(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)/'.config'
            config.mkdir()
            env = config/'room-ai.env'
            env.write_text('GEMINI_API_KEY=first\n')
            with patch.object(hw.Path, 'home', return_value=Path(directory)):
                self.assertEqual(hw.key(), 'first')
                env.write_text('GEMINI_API_KEY=changed\n')
                self.assertEqual(hw.key(), 'first')

    def test_speaker_lookup_is_cached(self):
        payload = json.dumps([{'id': 88, 'info': {'props': {
            'media.class': 'Audio/Sink', 'node.name': hw.SINK_PREFIX+'.a2dp-sink'}}}])
        result = subprocess.CompletedProcess(['pw-dump'], 0, payload, '')
        with patch.object(hw, 'run', return_value=result) as run:
            self.assertEqual(hw.speaker()['id'], 88)
            self.assertEqual(hw.speaker()['id'], 88)
            self.assertEqual(run.call_count, 1)

    def test_google_response_returns_connection_to_pool(self):
        connection = FakeConnection()
        with patch.object(hw, '_connection', return_value=connection), \
             patch.object(hw, '_return_connection') as returned, \
             patch.object(hw, 'key', return_value='test-only'):
            with hw.google_response('/test', {'hello':'world'}) as response:
                self.assertEqual(response.read(), b'{}')
        self.assertEqual(connection.request_count, 1)
        returned.assert_called_once_with(connection)


if __name__ == '__main__':
    unittest.main()
