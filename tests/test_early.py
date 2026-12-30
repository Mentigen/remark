import unittest
from unittest.mock import Mock
from early import finish
try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipIf(np is None, 'requires numpy in recognition environment')
class Pause(unittest.TestCase):
    def test_clean_unknown_before_injection(self):
        audio = np.array([.32, .21, 0.])
        session = Mock(audio=audio, rate=16000, language=None, result='Текст <unk> готов.')
        decode = Mock(return_value='<unk>.')
        self.assertEqual(finish(session, decode, audio, sample_rate=16000), 'Текст готов.')
        decode.assert_not_called()
        self.assertEqual(finish(None, decode, audio, sample_rate=16000), '')

    def test_silence_only(self):
        prefix = np.array([.32, .21, 0.])
        s = Mock(audio=prefix, rate=16000, language=None, result='first')
        full = Mock(return_value='full')
        for data, expected in [([.32, .21, 0., 0.], 'first'),
                               ([.32, .21, 0., .03], 'full'),
                               ([.11, .21, 0.], 'full'), ([.32], 'full')]:
            self.assertEqual(finish(s, full, np.array(data), sample_rate=16000), expected)
        self.assertEqual(full.call_count, 3)

    def test_endpoint_memory_and_tail(self):
        import tracemalloc
        from early import endpoint

        audio = np.full(720000, .1, dtype=np.float32)
        endpoint(audio, 16000)
        for pause in (0, 4000, 4001):
            audio[len(audio) - pause:] = 0
            with self.subTest(pause=pause):
                tracemalloc.start()
                try:
                    result = endpoint(audio, 16000)
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                np.testing.assert_array_equal(result, audio[:len(audio) - pause + 4000])
                self.assertLess(peak, 2400000)

        for samples in ([], [0], [.0009], [np.nan], [np.inf], [-np.inf]):
            signal = np.array(samples + [0] * 5 if samples else [], dtype=np.float32)
            self.assertIs(endpoint(signal, 4), signal)
        for threshold in (.001, -.001):
            signal = np.array([.1, 0, threshold, 0, 0], dtype=np.float32)
            np.testing.assert_array_equal(endpoint(signal, 4), signal[:4])

    def test_tail(self):
        from early import endpoint
        a = np.r_[.8, np.zeros(150), .003, np.zeros(70)]
        np.testing.assert_array_equal(endpoint(a, 100), a[:177])
        np.testing.assert_array_equal(endpoint(a[:154], 100), a[:154])

    def test_stop_during_preview_publication(self):
        import socket
        import tempfile
        import threading
        from pathlib import Path
        from unittest.mock import patch
        import actions
        import early

        paused = threading.Event()
        resume = threading.Event()
        attempted = threading.Event()
        cleared = threading.Event()

        class ObservedLock:
            def __enter__(self):
                if threading.current_thread() is stopper:
                    attempted.set()
                lock.acquire()

            def __exit__(self, *args):
                lock.release()

        class Draft(str):
            def __getitem__(self, key):
                paused.set()
                resume.wait(5)
                return super().__getitem__(key)

        def cancel():
            session.stop()
            cleared.set()

        def request():
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(2)
                client.connect(str(directory / 'remark-replay.sock'))
                client.sendall(b'preview')
                return client.makefile('rb').read().decode()

        replay = actions.Replay()
        lock = replay.lock
        replay.lock = ObservedLock()
        owner = Mock(is_recording=True)
        owner.audio_capture.sample_rate = 4
        owner.audio_capture.get_current_audio_copy.return_value = np.array([1., 0., 0., 0.])
        previous = 'начало' + 'я' * 140
        owner.whisper_manager.transcribe_audio.return_value = Draft('новый текст')
        with tempfile.TemporaryDirectory() as tmp, patch('actions.recent', replay), \
                patch('actions.runtime', return_value=Path(tmp)), \
                patch('early.settings', return_value={'preview': True}):
            directory = Path(tmp)
            session = early.Session(owner)
            stopper = threading.Thread(target=cancel, daemon=True)
            replay.preview = previous
            replay.serve()
            self.assertEqual(request(), previous[-140:])
            session.worker.start()
            try:
                self.assertTrue(paused.wait(3))
                stopper.start()
                # Without locking, let stop finish clearing before the stale write.
                if lock.locked():
                    self.assertTrue(attempted.wait(2))
                else:
                    self.assertTrue(cleared.wait(2))
            finally:
                resume.set()
            stopper.join(3)
            session.worker.join(3)
            self.assertTrue(cleared.is_set())
            self.assertFalse(stopper.is_alive() or session.worker.is_alive())
            self.assertEqual((replay.preview, request()), ('', ''))
