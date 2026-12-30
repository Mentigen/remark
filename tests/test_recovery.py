import gc
import io
import os
import socket
import subprocess
import sys
import weakref
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import recall
from panel.status_feed import sample
from recall import Recent


class Recovery(unittest.TestCase):
    def test_background_display_focus(self):
        script = """
from unittest.mock import Mock
from mac_hold import Hold
import standalone

standalone.MAC = False
standalone.sources = lambda process: None

def check(app, win, timer):
    win.result.setPlainText('Черновик')
    win.recover('Первая')
    win.showMinimized()
    app.processEvents()
    assert win.isMinimized()
    win.showNormal = Mock(wraps=win.showNormal)
    win.raise_ = Mock(wraps=win.raise_)
    win.hold = Hold.__new__(Hold)
    win.hold.lib = Mock()
    win.hold.lib.remark_insert.return_value = False
    win.hold.active = True
    win.display(text, ok)
    win.hold.lib.remark_clear.assert_called_once_with()
    assert not win.hold.active
    assert win.result.toPlainText() == 'Черновик'
    assert win.pending.itemData(0) == 'Первая'
    if text:
        win.showNormal.assert_called_once_with()
        win.raise_.assert_called_once_with()
        assert not win.isMinimized()
        assert win.pending.count() == 2
        assert win.recovery.isVisible() and win.recovery.toPlainText() == text
    else:
        win.hold.lib.remark_insert.assert_not_called()
        win.showNormal.assert_not_called()
        win.raise_.assert_not_called()
        assert win.isMinimized()
        assert win.pending.count() == 1
        assert win.recovery.toPlainText() == 'Первая'
    win.hold = None
    timer.singleShot(0, app.quit)

standalone.desktop(check)
"""
        for text, ok in [('', True), ('', False), ('Вторая', True)]:
            with self.subTest(text=text, ok=ok), tempfile.TemporaryDirectory() as root:
                env = dict(os.environ, HOME=root, USERPROFILE=root, XDG_CONFIG_HOME=root,
                           QT_QPA_PLATFORM='offscreen', HF_HUB_OFFLINE='1')
                scenario = f'text, ok = {text!r}, {ok}\n' + script
                subprocess.run([sys.executable, '-c', scenario], env=env, timeout=15, check=True)

    def test_dismiss_updates_pending_status(self):
        try:
            import PyQt6
            import numpy
        except ImportError:
            self.skipTest('requires Qt and NumPy')
        script = '''
from unittest.mock import Mock
import standalone

standalone.MAC = False
standalone.sources = lambda process: None

def check(app, win, timer):
    win.result.setPlainText('Гамма')
    win.hold = Mock()
    win.hold.deliver.return_value = False
    for text in ('А', 'Б'):
        win.hold.active = True
        win.display(text, True)
        win.hold.deliver.assert_called_once_with(text)
        win.hold.deliver.reset_mock()
    win.hold = None

    def snapshot():
        return (win.pending.count(), win.pending.isVisible(), win.pending.currentData(),
                win.recovery.isVisible(), win.recovery.toPlainText(),
                win.result.toPlainText(), win.status.text())

    assert snapshot() == (2, True, 'Б', True, 'Б', 'Гамма',
                          'Не удалось вставить. Скопируй выбранную диктовку и нажми ⌘V')
    win.pending.setCurrentIndex(0)
    assert win.copy_recovery.text() == 'Скопировать выбранную диктовку'
    assert win.dismiss_recovery.text() == 'Закрыть выбранную диктовку'
    clipboard = Mock()
    app.clipboard = Mock(return_value=clipboard)
    win.copy_recovery.click()
    clipboard.setText.assert_called_once_with('А')
    assert snapshot() == (2, True, 'А', True, 'А', 'Гамма',
                          'Не удалось вставить. Скопируй выбранную диктовку и нажми ⌘V')
    win.dismiss_recovery.click()
    first = snapshot()
    win.dismiss_recovery.click()
    last = snapshot()
    assert last == (0, False, None, False, '', 'Гамма', 'Черновик не изменён'), last
    assert first == (1, True, 'Б', True, 'Б', 'Гамма', 'Осталась 1 диктовка'), first

    for count, expected in [(2, 'Осталось 2 диктовки'), (5, 'Осталось 5 диктовок')]:
        while win.pending.count() <= count:
            win.recover('Тест')
        win.dismiss_recovery.click()
        assert win.status.text() == expected, win.status.text()
    timer.singleShot(0, app.quit)

standalone.desktop(check)
'''
        with tempfile.TemporaryDirectory() as root:
            env = dict(os.environ, HOME=root, USERPROFILE=root, XDG_CONFIG_HOME=root,
                       QT_QPA_PLATFORM='offscreen', HF_HUB_OFFLINE='1')
            subprocess.run([sys.executable, '-c', script], env=env, timeout=15, check=True)

    @unittest.skipUnless(hasattr(socket, 'AF_UNIX'), 'requires Unix sockets')
    def test_recall_restart_after_accept_error(self):
        root = self.enterContext(tempfile.TemporaryDirectory(dir='/tmp' if os.name == 'posix' else None))
        (Path(root) / 'hyprwhspr').mkdir()
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=root, REMARK_RECALL='1',
                                     REMARK_HISTORY='2'))
        self.enterContext(patch.object(recall, 'recent', Recent(recall.history_size())))
        self.enterContext(patch.object(recall, 'running', False))
        self.enterContext(patch.object(recall, 'startup', threading.Lock()))
        copy = self.enterContext(patch('recall.subprocess.run'))
        timed_out = threading.Event()
        stop = threading.Event()
        workers = []
        listeners = []
        real_socket = socket.socket

        class Listener(real_socket):
            timeout_pending = True

            def accept(self):
                if self is listeners[0]:
                    if self.timeout_pending:
                        self.timeout_pending = False
                        raise socket.timeout()
                    timed_out.set()
                    stop.wait(5)
                    raise OSError('accept failed')
                if stop.is_set():
                    raise OSError('stop')
                return super().accept()

            def close(self):
                super().close()
                if self is listeners[0]:
                    raise OSError('close failed')

        def listen(*args):
            listener = Listener(*args)
            listeners.append(listener)
            return listener

        def remember(text):
            with patch.object(socket, 'socket', listen):
                recall.remember(text)

        original_serve = recall.serve

        def serve(server, *args):
            workers.append(threading.current_thread())
            original_serve(server, *args)

        self.enterContext(patch.object(recall, 'serve', serve))
        try:
            remember('A')
            self.assertTrue(timed_out.wait(3))
            self.assertTrue(recall.running)
            self.assertEqual(recall.recent.get(), 'A')
            stop.set()
            workers[0].join(3)
            self.assertFalse(workers[0].is_alive())
            self.assertEqual(listeners[0].fileno(), -1)
            self.assertFalse(recall.recent.items)
            self.assertFalse(recall.running)

            stop.clear()
            remember('B')
            self.assertEqual(len(listeners), 2)
            for command, expected in [(b'1', b'ok'), (b'2', b'empty')]:
                with real_socket(socket.AF_UNIX) as client:
                    client.settimeout(3)
                    client.connect(recall.endpoint())
                    client.sendall(command + b'\n')
                    self.assertEqual(client.recv(16), expected)
            copy.assert_called_once_with(['wl-copy'], input=b'B', check=True, timeout=3)
        finally:
            stop.set()
            for worker in workers:
                worker.join(3)
                self.assertFalse(worker.is_alive())

    @patch('recall.time')
    def test_suspend(self, clock):
        clock.CLOCK_BOOTTIME = 7
        clock.monotonic.return_value = 100
        clock.clock_gettime.return_value = 1000
        recent = Recent()
        recent.add('synthetic')
        clock.clock_gettime.return_value += 600
        self.assertIsNone(recent.get())
        self.assertFalse(recent.items)
        clock.clock_gettime.assert_called_with(7)

    @patch('recall.time')
    def test_ttl_without_boottime(self, clock):
        del clock.CLOCK_BOOTTIME
        clock.monotonic.return_value = 100
        recent = Recent()
        recent.add('synthetic')
        clock.monotonic.return_value = 399
        self.assertEqual(recent.get(), 'synthetic')
        clock.monotonic.return_value = 400
        self.assertIsNone(recent.get())
        self.assertFalse(recent.items)

    def test_release_after_copy(self):
        class Text(str):
            pass

        def request(command):
            client = MagicMock()
            client.makefile.return_value = io.BytesIO(command + b'\n')
            return client

        for action in ('expiry', 'clear'):
            with self.subTest(action=action), patch.object(recall, 'recent', Recent()) as recent, \
                    patch('recall._now', return_value=0) as clock, \
                    patch('recall.subprocess.run') as copy:
                text = Text('synthetic')
                ref = weakref.ref(text)
                recent.add(text)
                del text
                first = request(b'1')
                clear = request(b'clear')
                last = request(b'1')

                def connections():
                    yield first, None
                    first.sendall.assert_called_once_with(b'ok')
                    if action == 'expiry':
                        clock.return_value = 301
                        yield socket.timeout()
                    else:
                        yield clear, None
                        clear.sendall.assert_called_once_with(b'ok')
                    self.assertFalse(recent.items)
                    gc.collect()
                    self.assertIsNone(ref())
                    yield last, None
                    yield OSError()

                server = MagicMock()
                server.accept.side_effect = connections()
                recall.serve(server)
                last.sendall.assert_called_once_with(b'empty')
                copy.assert_called_once_with(['wl-copy'], input=b'synthetic', check=True, timeout=3)

    def test_expiry_out_of_order(self):
        recent = Recent(limit=2, ttl=300)
        with patch('recall._now', return_value=10) as clock:
            recent.add('Б')
            clock.return_value = 11
            recent.add('А', expires_at=300)
            clock.return_value = 300
            self.assertEqual(recent.get(0), 'Б')
            self.assertIsNone(recent.get(1))
            self.assertEqual(list(recent.items), [(310, 'Б')])
            clock.return_value = 310
            self.assertIsNone(recent.get())
            self.assertFalse(recent.items)

    def test_add_expires_old_entries(self):
        with patch('recall._now', return_value=0) as clock:
            recent = Recent(limit=3, ttl=300)
            recent.add('A')
            clock.return_value = 100
            recent.add('B')
            clock.return_value = 300
            recent.add('C')
            self.assertEqual([text for _, text in recent.items], ['C', 'B'])
            clock.return_value = 400
            self.assertIsNone(recent.get(1))
            self.assertEqual(recent.get(0), 'C')

    def test_expiry(self):
        with patch('recall._now', return_value=0) as clock:
            r = Recent()
            r.add('one')
            r.add('two')
            self.assertEqual(r.get(), 'two')
            self.assertIsNone(r.get(1))
            clock.return_value = 301
            self.assertIsNone(r.get())

    def test_mic_reconnect_and_stale_feed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            error = root / '.mic_zero_volume'
            error.touch()
            self.assertEqual(sample(root)['phase'], 'mic_error')
            os.utime(error, (1, 1))
            self.assertEqual(sample(root)['phase'], 'idle')
            (root/'recording_status').write_text('true')
            feed = root/'mic_osd_level_feed'
            feed.write_text('0.4 ' + '0.05 '*26)
            self.assertEqual(len(sample(root)['bars']), 13)
            os.utime(feed, (1, 1))
            self.assertEqual(sample(root)['level'], 0)

    def test_limit_and_clear(self):
        r = Recent(2)
        for text in ['old', 'middle', 'new']:
            r.add(text)
        self.assertEqual([r.get(i) for i in range(3)], ['new', 'middle', None])
        r.clear()
        self.assertIsNone(r.get())

    def test_socket_pair(self):
        # Exercise the actual byte protocol even where named Unix sockets are forbidden.
        server = MagicMock()
        with patch.object(recall, 'recent', Recent(2)), patch.object(recall.subprocess, 'run') as copy:
            recall.recent.add('first')
            recall.recent.add('second')
            for command, expected in [(b'2', b'ok'), (b'clear', b'ok'), (b'1', b'empty')]:
                client, peer = socket.socketpair()
                with client, peer:
                    client.settimeout(2)
                    server.accept.side_effect = [(peer, None), OSError()]
                    client.sendall(command + b'\n')
                    recall.serve(server)
                    self.assertEqual(client.recv(16), expected)
            copy.assert_called_once_with(['wl-copy'], input=b'first', check=True, timeout=3)

    def test_socket(self):
        import socket
        import threading
        import recall
        with tempfile.TemporaryDirectory() as d, patch.object(recall, 'recent', Recent(2)), \
                patch.object(recall.subprocess, 'run') as copy:
            recall.recent.add('first')
            recall.recent.add('second')
            listener = socket.socket(socket.AF_UNIX)
            try:
                listener.bind(d + '/test')
            except PermissionError:
                listener.close()
                if os.environ.get('REMARK_SANDBOX_TEST') == '1':
                    self.skipTest('Sandbox prohibits named socket bind; socketpair tested separately')
                raise
            listener.listen(1)
            thread = threading.Thread(target=recall.serve, args=(listener,), daemon=True)
            thread.start()
            for command, expected in [(b'2', b'ok'), (b'clear', b'ok'), (b'1', b'empty')]:
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(3)
                    client.connect(d + '/test')
                    client.sendall(command + b'\n')
                    self.assertEqual(client.recv(16), expected)
            copy.assert_called_once_with(['wl-copy'], input=b'first', check=True, timeout=3)
            listener.close()
            thread.join(2)

    def test_mic_error_without_inotify(self):
        import json
        from panel import status_feed as feed

        def observe(age=0, next_phase=None):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                marker = root / '.mic_zero_volume'
                marker.touch()
                start = marker.stat().st_mtime + age
                elapsed = 0
                sleeps = []
                frames = []

                def sleep(seconds):
                    nonlocal elapsed
                    if elapsed >= 3 or len(sleeps) >= 100:
                        raise StopIteration
                    sleeps.append(seconds)
                    elapsed += seconds

                def display(line, **kwargs):
                    phase = json.loads(line)['phase']
                    frames.append((phase, elapsed))
                    if phase == 'mic_error' and next_phase:
                        (root / 'visualizer_state').write_text(next_phase)

                with patch.object(feed.IdleWatch, 'arm', return_value=None), \
                        patch.object(feed.time, 'time', lambda: start + elapsed), \
                        patch.object(feed.time, 'sleep', sleep), \
                        patch.object(feed, 'sample', wraps=feed.sample) as samples, \
                        patch('builtins.print', display):
                    with self.assertRaises(StopIteration):
                        feed.run(root, simulated=False)
                    return samples.call_count, frames, sleeps

        count, frames, _ = observe()
        _, recording, _ = observe(next_phase='recording')
        _, expired, sleeps = observe(age=4.96)
        self.assertEqual(frames, [('mic_error', 0)])
        self.assertLessEqual(count, 31)
        self.assertEqual(recording[1][0], 'recording')
        self.assertLessEqual(recording[1][1], .1)
        self.assertAlmostEqual(sleeps[0], .04, places=6)
        self.assertEqual(expired[1][0], 'idle')
        self.assertAlmostEqual(expired[1][1], .04, places=6)

    def test_processing_waits_and_reads_state_changed_before_rearm(self):
        from panel import status_feed as feed

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            state = root / 'visualizer_state'
            state.write_text('processing')
            (root / 'recording_status').write_text('false')

            def wake():
                state.write_text('idle')
                yield
                raise RuntimeError('stop')

            with patch.object(feed.IdleWatch, 'arm', return_value=None), \
                    patch.object(feed.IdleWatch, 'wait', side_effect=wake()) as wait, \
                    patch.object(feed.time, 'sleep', side_effect=AssertionError('polling')), \
                    patch('builtins.print') as output:
                with self.assertRaisesRegex(RuntimeError, 'stop'):
                    feed.run(root)
                self.assertEqual(wait.call_count, 2)
                self.assertIn('"idle"', output.call_args.args[0])

    def test_mic_error_waits_until_marker_expires(self):
        from panel import status_feed as feed

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            marker = root / '.mic_zero_volume'
            marker.touch()
            now = marker.stat().st_mtime
            waits = []

            def timeout(readers, writers, errors, seconds):
                nonlocal now
                waits.append(seconds)
                now += seconds
                if len(waits) == 6:
                    raise StopIteration
                return [], [], []

            with patch.object(feed.IdleWatch, 'arm', lambda self: setattr(self, 'fd', 10)), \
                    patch.object(feed.time, 'time', side_effect=lambda: now), \
                    patch.object(feed.time, 'sleep', side_effect=AssertionError('polling')), \
                    patch.object(feed.select, 'select', side_effect=timeout), \
                    patch('builtins.print') as output:
                with self.assertRaises(StopIteration):
                    feed.run(root)
                self.assertEqual(waits, [1] * 6)
                self.assertIn('"idle"', output.call_args.args[0])

    @unittest.skipUnless(__import__('sys').platform == 'linux', 'inotify')
    def test_idle_wake(self):
        from panel.status_feed import IdleWatch
        import time
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            watch = IdleWatch(root)
            watch.arm()
            self.assertGreaterEqual(watch.fd, 0)
            tmp = root / 'tmp'
            tmp.write_text('recording')
            tmp.replace(root/'visualizer_state')
            start = time.monotonic()
            watch.wait()
            self.assertLess(time.monotonic() - start, .3)
            self.assertEqual(sample(root)['phase'], 'recording')
            watch.close()
