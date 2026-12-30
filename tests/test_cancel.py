import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import standalone


@unittest.skipUnless(os.getenv('REMARK_SANDBOX_TEST') == '1', 'offscreen only')
class Cancellation(unittest.TestCase):
    def test_audio_handoff(self):
        # Keep the large allocations and Qt teardown out of the discovery process.
        subprocess.run(
            [sys.executable, '-c', 'from test_cancel import Cancellation; Cancellation()._audio_handoff()'],
            env={**os.environ, 'PYTHONPATH': os.path.dirname(os.path.abspath(__file__))},
            check=True,
            timeout=60,
        )

    def _audio_handoff(self):
        import tracemalloc

        def check(app, win, timer):
            try:
                win.requested = True
                with patch.object(win.decode, 'start') as start:
                    with patch.object(standalone, 'LIMIT', 3200), patch.object(win.rec, 'readAllStandardOutput', return_value=b'AB' * 1600):
                        win.requested = False
                        win.finished()
                        self.assertTrue(win.requested)
                        start.assert_called_once()
                        self.assertEqual(win.decode.raw, b'AB' * 1600)

                    for size in (9600000, 3201, standalone.LIMIT + 2):
                        with self.subTest(size=size):
                            win.buffer = bytearray(b'AB') * (size // 2)
                            if size % 2:
                                win.buffer.append(1)
                            buffer = win.buffer
                            start.reset_mock()
                            tracemalloc.start()
                            try:
                                win.finished()
                                peak = tracemalloc.get_traced_memory()[1]
                            finally:
                                tracemalloc.stop()
                            start.assert_called_once_with()
                            self.assertFalse(buffer)
                            self.assertIsInstance(win.decode.raw, bytes)
                            self.assertEqual(win.decode.raw, b'AB' * min(size // 2, standalone.LIMIT // 2))
                            if size == 9600000:
                                print('PCM peak bytes', peak)
                                self.assertLessEqual(peak, 2 * size - 9000000)
            finally:
                win.close()
                timer.singleShot(0, app.quit)

        with patch.object(standalone, 'MAC', False), patch.object(standalone, 'sources', return_value=[]):
            standalone.desktop(check)

    @unittest.skipIf(sys.platform == 'win32', 'requires POSIX signals')
    def test_retry_after_cancelled_start_failure(self):
        # Keep QApplication teardown separate from test_recording on macOS.
        subprocess.run(
            [sys.executable, '-c', 'from test_cancel import Cancellation; Cancellation()._retry()'],
            env={**os.environ, 'PYTHONPATH': os.path.dirname(os.path.abspath(__file__))},
            check=True,
            timeout=30,
        )

    def _retry(self):
        from PyQt6.QtCore import QProcess
        from PyQt6.QtTest import QSignalSpy

        def check(app, win, timer):
            start = win.rec.start
            try:
                failed = QSignalSpy(win.rec.errorOccurred)
                with tempfile.TemporaryDirectory() as folder, patch.object(
                    win.rec, 'start', lambda *_: start(os.path.join(folder, 'parecord'), [])
                ):
                    win.record.click()
                    # On macOS SIGTERM can kill the child before Qt reports the exec error.
                    with patch.object(win.rec, 'terminate'):
                        win.abort()
                    deadline = time.monotonic() + win.abort_timer.remainingTime() / 1000
                    self.assertTrue(win.abort_timer.isActive())
                    self.assertTrue(failed or failed.wait(1500))
                    self.assertEqual(failed[0][0], QProcess.ProcessError.FailedToStart)
                    with self.subTest('failed start'):
                        self.assertFalse(win.abort_timer.isActive())

                script = ("import os, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                          "os.write(1, b'AB' * 3200); time.sleep(10)")
                ready = QSignalSpy(win.rec.readyReadStandardOutput)
                done = QSignalSpy(win.rec.finished)
                with patch.object(win.rec, 'start', lambda *_: start(sys.executable, ['-c', script])), \
                        patch.object(win.decode, 'start') as decode:
                    win.record.click()
                    self.assertTrue(ready or ready.wait(1500))
                    self.assertEqual(len(win.buffer), 6400)
                    self.assertLess(time.monotonic(), deadline)
                    win.record.click()
                    self.assertTrue(win.abort_timer.isActive())
                    with self.subTest('retry timer'):
                        self.assertEqual(win.cancelled_session, win.session)
                    self.assertTrue(done or done.wait(2000))
                    decode.assert_called_once_with()
                    self.assertEqual(win.decode.raw, b'AB' * 3200)
            finally:
                win.close()
                timer.singleShot(0, app.quit)

        with patch.object(standalone, 'MAC', False), patch.object(standalone, 'sources', return_value=[]):
            standalone.desktop(check)

    def test_recording(self):
        from PyQt6.QtCore import QProcess
        from PyQt6.QtTest import QSignalSpy, QTest

        def check(app, win, timer):
            start = win.rec.start

            def launch(program, args):
                start(sys.executable, ['-c', script])

            def begin():
                win.record.click()
                self.assertTrue(QSignalSpy(win.rec.readyReadStandardOutput).wait(1500))
                self.assertGreaterEqual(len(win.buffer), 6400)

            def end(action):
                done = QSignalSpy(win.rec.finished)
                action()
                self.assertTrue(done or done.wait(2000))
                self.assertEqual(win.rec.state(), QProcess.ProcessState.NotRunning)
                self.assertFalse(win.buffer)

            with patch.object(win.rec, 'start', launch), patch.object(win.decode, 'start') as decode:
                try:
                    pcm = "import os,time; os.write(1, b'AB' * 3200); "
                    stubborn = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); " + pcm + "time.sleep(10)"
                    win.buffer = bytearray(b'CD' * 1599)
                    with patch.object(standalone, 'LIMIT', 3200), patch.object(
                        win.rec, 'readAllStandardOutput', return_value=b'CD'
                    ):
                        win.finished()
                    finished_at = time.monotonic()
                    decode.assert_called_once()
                    self.assertEqual(win.decode.raw, b'CD' * 1600)
                    win.decode.finished.emit()

                    script = stubborn
                    begin()
                    self.assertLess(time.monotonic() - finished_at, 1)
                    with self.subTest('timer after final read'):
                        self.assertFalse(win.abort_timer.isActive())
                    cancelled = QSignalSpy(win.rec.finished)
                    decode.reset_mock()
                    self.assertEqual(len(win.buffer), 6400)
                    with patch.object(win.overlay, 'feed') as feed, patch.object(win.level, 'setValue') as level:
                        win.abort()
                        with self.subTest('immediately after abort'):
                            self.assertEqual(len(win.buffer), 0)
                        for _ in range(10):
                            win.consume(b'AB' * 1600)
                        self.assertFalse(cancelled)
                        self.assertEqual(len(win.buffer), 0)
                        feed.assert_not_called()
                        level.assert_not_called()
                    try:
                        self.assertTrue(cancelled or cancelled.wait(1500))
                    finally:
                        if win.rec.state() != QProcess.ProcessState.NotRunning:
                            win.rec.kill()
                            win.rec.waitForFinished()
                    self.assertFalse(win.buffer)
                    decode.assert_not_called()

                    script = "import os; os.write(1, b'EF' * 1600)"
                    end(win.record.click)
                    decode.assert_called_once()
                    self.assertEqual(win.decode.raw, b'EF' * 1600)
                    win.decode.finished.emit()
                    decode.reset_mock()

                    script = stubborn
                    begin()
                    end(win.abort)
                    decode.assert_not_called()
                    self.assertTrue(win.record.isEnabled())

                    begin()
                    started = time.monotonic()
                    end(win.record.click)
                    self.assertLess(time.monotonic() - started, 2)
                    decode.assert_called_once()
                    self.assertEqual(win.decode.raw, b'AB' * 3200)
                    win.decode.finished.emit()
                    decode.reset_mock()

                    script = pcm + "time.sleep(1.2); os.write(1, bytes(6400)); time.sleep(10)"
                    begin()
                    self.assertTrue(QSignalSpy(win.rec.readyReadStandardOutput).wait(1800))
                    self.assertEqual(len(win.buffer), 12800)
                    end(win.stop)
                    decode.assert_called_once()
                    self.assertEqual(len(win.decode.raw), 12800)

                    win.decode.finished.emit()

                    def stop_then_cancel():
                        win.record.click()
                        QTest.qWait(300)
                        win.abort()
                        self.assertTrue(0 < win.abort_timer.remainingTime() < 850)

                    script = stubborn
                    decode.reset_mock()
                    begin()
                    end(stop_then_cancel)

                    decode.assert_not_called()
                    for size in (3198, 3200, 64000):
                        script = f"import sys; sys.stdout.buffer.write(b'CD' * {size // 2}); sys.exit(1)"
                        end(win.record.click)
                        self.assertEqual(win.rec.exitCode(), 1)
                        if size < 3200:
                            decode.assert_not_called()
                            continue
                        decode.assert_called_once()
                        self.assertEqual(win.decode.raw, b'CD' * (size // 2))
                        win.decode.ready.emit('диктовка', True)
                        win.decode.finished.emit()
                        decode.reset_mock()
                        if size == 3200:
                            self.assertEqual(win.result.toPlainText(), 'диктовка')
                            win.result.insertPlainText('!')
                        else:
                            self.assertEqual(win.result.toPlainText(), 'диктовка!')
                            self.assertEqual(win.pending.currentData(), 'диктовка')

                    script = "import os,time; os.write(1, b'AB' * 3200); time.sleep(10)"
                    begin()
                    end(win.stop)
                    decode.assert_called_once()
                    self.assertEqual(win.decode.raw, b'AB' * 3200)
                finally:
                    win.close()
                    timer.singleShot(0, app.quit)

        with patch.object(standalone, 'MAC', False), patch.object(standalone, 'sources', return_value=[]):
            standalone.desktop(check)
