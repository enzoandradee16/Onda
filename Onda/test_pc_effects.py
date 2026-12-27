"""PC effects: real synthetic audio, neutral pitch and bounded backend handoff."""

from array import array
import math
import os
import time
import unittest
import wave


@unittest.skipUnless(os.environ.get('ONDA_QT_TESTS') and os.environ.get('ONDA_FFMPEG'), 'PC audio integration')
class PcEffectsTests(unittest.TestCase):
    from test_qt_workspace import NativeDesktopTests as Fixture

    setUpClass = classmethod(Fixture.setUpClass.__func__)
    setUp = Fixture.setUp
    tearDown = Fixture.tearDown
    wait_for = Fixture.wait_for

    def tone(self, path, seconds):
        samples = array('h')
        for i in range(44100 * seconds):
            value = round(4000 * math.sin(2 * math.pi * 440 * i / 44100))
            samples.extend((value, value))
        with wave.open(str(path), 'wb') as output:
            output.setparams((2, 2, 44100, 0, 'NONE', ''))
            output.writeframes(samples.tobytes())

    def test_100_percent_reverb_keeps_440_hz_with_either_pitch_option(self):
        from jukebox import cache_root
        from playback_effects import PreparedEffects, prepare

        base = cache_root() / 'neutral-pitch-fixture'
        base.mkdir(parents=True)
        self.tone(base / 'audio.wav', 3)
        for keep_pitch in (False, True):
            effects = dict(enabled=True, speed=100, reverb=25, keep_pitch=keep_pitch, pitch_shift=0)
            self.assertEqual(prepare(base, effects), '')
            path = PreparedEffects(base).path((100, 25, keep_pitch))
            with wave.open(str(path), 'rb') as sound:
                self.assertEqual(sound.getframerate(), 44100)
                sound.setpos(round(1.5 * 44100))
                samples = array('h', sound.readframes(44100))[::2]
            crossings = [i - samples[i] / (samples[i + 1] - samples[i])
                         for i in range(len(samples) - 1) if samples[i] <= 0 < samples[i + 1]]
            frequency = (len(crossings) - 1) * 44100 / (crossings[-1] - crossings[0])
            self.assertAlmostEqual(frequency, 440, delta=0.05)

    def test_local_effect_handoff_does_not_use_the_long_song_transition(self):
        from jukebox import prepare

        source = self.root / 'handoff-tone.wav'
        self.tone(source, 8)
        prepared = prepare(source, os.environ['ONDA_FFMPEG'])
        bridge = self.bridge
        bridge.config_provider = lambda: dict(ffmpeg=os.environ['ONDA_FFMPEG'])
        bridge.preferences.update(jukebox_gradual_transition=True, jukebox_transition_seconds=10)
        bridge._params = (45, 35, 0, True)
        bridge.model = dict(_stream=dict(url=str(source)), _local_playback=str(source), duration=8, title='Tone', beats=[0, 8])
        bridge.playlist = [dict(id='local', kind='file', source=str(source), title='Tone', analysis='ready')]
        bridge.queue_index = 0
        bridge._prepared['local'] = prepared
        bridge.update_state(ready=True)
        bridge.playPause()
        self.wait_for(lambda: bridge.sourcePosition > 0.3)
        original = bridge.online
        original_cancel = bridge.cancelled
        bridge.setEffects(dict(enabled=True, speed=100, reverb=25, pitch_shift=0))
        self.assertFalse(original_cancel.is_set())
        self.wait_for(lambda: not bridge.model.get('_stream') and not bridge.model.get('_local_playback'))
        switched = time.monotonic()
        self.wait_for(original_cancel.is_set, timeout=1000)
        self.assertLess(time.monotonic() - switched, 0.6)
        self.wait_for(lambda: bridge._elapsed > 0.1)
        self.assertTrue(original.stopped.is_set())
        self.assertIsNone(bridge.online.outgoing)
        self.assertTrue(bridge._state['playing'])
        self.assertFalse(bridge._state.get('effects_pending', False))
        self.assertEqual(bridge._state.get('effects_error', ''), '')


if __name__ == '__main__':
    unittest.main()
