import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import guard
import recall


class ObservedLock:
    def __init__(self):
        self.lock = threading.Lock()
        self.contended = threading.Event()
        self.published = []

    def acquire(self, blocking=True):
        if self.lock.acquire(False):
            return True
        self.contended.set()
        return blocking and self.lock.acquire(timeout=5)

    def release(self):
        self.published.append((recall.running, recall.recent.get()))
        self.lock.release()

    def __enter__(self):
        if not self.acquire():
            raise TimeoutError()

    def __exit__(self, *args):
        self.release()


@unittest.skipUnless(os.name == 'posix', 'requires Unix sockets and shell')
class RecallStart(unittest.TestCase):
    def replace(self, obj, name, value):
        return self.enterContext(patch.object(obj, name, value, create=True))

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/tmp')))
        (root / 'hyprwhspr').mkdir()
        self.calls = root / 'calls'
        copier = root / 'wl-copy'
        copier.write_text('#!/bin/sh\ncat >> "$XDG_RUNTIME_DIR/calls"\necho >> "$XDG_RUNTIME_DIR/calls"\n')
        copier.chmod(0o700)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(root), REMARK_RECALL='1',
                                     PATH=f'{root}:/usr/bin:/bin'))
        os.environ.pop('REMARK_HISTORY', None)
        self.replace(recall, 'recent', recall.Recent(limit=1))
        self.replace(recall, 'running', False)
        self.replace(recall, 'startup', ObservedLock())
        if hasattr(recall, 'state_lock'):
            self.replace(recall, 'state_lock', ObservedLock())
            self.replace(recall, 'starting', False)
            self.replace(recall, 'pending', None)

        self.ready = threading.Event()
        self.resume = threading.Event()
        self.stop = threading.Event()
        self.workers = []
        self.errors = []
        self.listeners = []
        self.failure = None
        self.start = recall._start_server
        stop = self.stop
        case = self

        class Listener(socket.socket):
            def bind(self, path):
                if case.failure == 'bind':
                    case.pause()
                    raise OSError('bind')
                super().bind(path)
                case.bound = self

            def accept(self):
                if case.failure == 'accept' or stop.is_set():
                    raise OSError('accept')
                return super().accept()

            def close(self):
                super().close()
                if case.failure:
                    raise OSError('close')

        original = recall.serve

        def serve(server, *args):
            self.listeners.append((server, threading.current_thread()))
            self.capture(original, server, *args)

        self.replace(recall, 'serve', serve)
        self.replace(socket, 'socket', Listener)
        self.addCleanup(self.shutdown)

    def capture(self, function, *args):
        try:
            function(*args)
        except Exception as error:
            self.errors.append(error)

    def launch(self, text):
        worker = threading.Thread(target=self.capture, args=(recall.remember, text), daemon=True)
        self.workers.append(worker)
        worker.start()
        return worker

    def join(self, worker):
        worker.join(6)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.errors, [])

    def shutdown(self):
        self.resume.set()
        self.stop.set()
        for worker in self.workers:
            self.join(worker)
        for _, worker in self.listeners:
            self.join(worker)

    def pause(self):
        self.ready.set()
        if not self.resume.wait(5):
            raise TimeoutError()

    def check_copy(self, expected):
        for index, status, message in [(1, 0, ''), (2, 1, 'No recent result')]:
            result = subprocess.run([sys.executable, recall.__file__, '--copy', str(index)],
                                    capture_output=True, text=True, timeout=7)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual(result.stderr.strip(), message)
            self.assertEqual(self.calls.read_text(), expected + '\n')

    def request(self, data):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(4)
            client.connect(recall.endpoint())
            client.sendall(data)
            return client.recv(16)

    def test_clear_during_start(self):
        self.check_clear_during_start(False)

    def test_remember_after_clear_during_start(self):
        self.check_clear_during_start(True)

    def check_clear_during_start(self, add_after_clear):
        def start():
            started = self.start()
            self.pause()
            return started

        self.replace(recall, 'recent', recall.Recent(limit=2))
        self.replace(recall, '_start_server', start)
        first = self.launch('А')
        self.assertTrue(self.ready.wait(3))
        with patch.object(subprocess, 'run') as copy:
            self.assertEqual(self.request(b'clear\n'), b'ok')
            if add_after_clear:
                recall.remember('Б')
            self.resume.set()
            self.join(first)
            if add_after_clear:
                self.assertEqual(self.request(b'1\n'), b'ok')
                copy.assert_called_once_with(['wl-copy'], input='Б'.encode(), check=True, timeout=3)
                copy.reset_mock()
                self.assertEqual(self.request(b'2\n'), b'empty')
            else:
                self.assertEqual(self.request(b'1\n'), b'empty')
            copy.assert_not_called()

    def test_command_length_includes_newline(self):
        history = recall.Recent(limit=10)
        self.replace(recall, 'recent', history)
        entries = [f'entry-{i}' for i in range(10)]
        for entry in reversed(entries):
            recall.remember(entry)

        with patch.object(subprocess, 'run') as copy:
            self.assertEqual(self.request(b' ' * 31 + b'10\n'), b'')
            copy.assert_not_called()
            self.assertEqual([history.get(i) for i in range(10)], entries)
            for command in (b'10\n', b' ' * 29 + b'10\n'):
                copy.reset_mock()
                self.assertEqual(self.request(command), b'ok')
                copy.assert_called_once_with(['wl-copy'], input=entries[9].encode(),
                                             check=True, timeout=3)

    def check_restart(self):
        self.assertFalse(recall.running)
        self.assertFalse(recall.recent.items)
        if hasattr(recall, 'starting'):
            self.assertFalse(recall.starting)
            self.assertIsNone(recall.pending)
        self.failure = None
        recall._start_server = self.start
        self.join(self.launch('В'))
        self.check_copy('В')

    def test_cleanup_start_failure(self):
        with patch.object(threading.Thread, 'start', autospec=True, side_effect=RuntimeError()) as start:
            recall.remember('synthetic')
        start.assert_called_once()
        self.assertIs(start.call_args.args[0]._target, recall._expire_recent)
        self.assertEqual(self.bound.fileno(), -1)
        self.check_restart()

    def test_expiry_from_remember(self):
        clock = self.replace(recall, '_now', Mock(return_value=0))

        def start():
            if replacement:
                clock.return_value = 8
                recall.remember('Б')
            clock.return_value = delay
            return True

        self.replace(recall, '_start_server', start)
        for delay, replacement, expiry in [(10, False, 300), (10, True, 308), (300, False, 300)]:
            with self.subTest(delay=delay, replacement=replacement):
                recall.running = False
                recall.recent.clear()
                clock.return_value = 0
                recall.remember('А')
                self.assertEqual(len(recall.recent.items), int(delay < expiry))
                if delay < expiry:
                    clock.return_value = expiry - 1
                    self.assertEqual(recall.recent.get(), 'Б' if replacement else 'А')
                    clock.return_value = expiry
                    self.assertIsNone(recall.recent.get())

    def test_expiry_during_copy(self):
        history = self.replace(recall, 'recent', recall.Recent(limit=2, ttl=10))
        clock = self.replace(recall, '_now', Mock(return_value=0))
        recall.remember('old')
        clock.return_value = 5
        recall.remember('fresh')
        clock.return_value = 9

        def copy(*args, **kwargs):
            self.ready.set()
            return self.resume.wait(3)

        with patch.object(subprocess, 'run', copy), socket.socket(socket.AF_UNIX) as client:
            client.settimeout(4)
            client.connect(recall.endpoint())
            client.sendall(b'1\n')
            try:
                self.assertTrue(self.ready.wait(2))
                with history.lock:
                    self.assertEqual(list(history.items), [(15, 'fresh'), (10, 'old')])
                clock.return_value = 10
                deadline = time.monotonic() + 1.2
                while True:
                    with history.lock:
                        items = list(history.items)
                    if len(items) == 1 or time.monotonic() >= deadline:
                        break
                    time.sleep(0.01)
                self.assertEqual(items, [(15, 'fresh')])
            finally:
                self.resume.set()
            self.assertEqual(client.recv(16), b'ok')

    def test_history_during_start(self):
        history = self.replace(recall, 'recent', recall.Recent(limit=2))
        clock = self.replace(recall, '_now', Mock(return_value=0))

        def start():
            self.pause()
            return self.start()

        self.replace(recall, '_start_server', start)
        first = self.launch('А')
        self.assertTrue(self.ready.wait(3))
        clock.return_value = 8
        self.join(self.launch('Б'))
        self.resume.set()
        self.join(first)

        for now, expected in [(8, ('Б', 'А')), (300, ('Б', None)), (308, (None, None))]:
            with self.subTest(now=now):
                clock.return_value = now
                self.assertEqual((history.get(0), history.get(1)), expected)

    def test_focus_change_during_start(self):
        def start():
            self.pause()
            return self.start()

        self.replace(recall, '_start_server', start)
        self.replace(guard, 'settings', lambda: {})
        self.replace(guard, 'format_text', lambda text, *_: text)
        self.replace(guard, 'resolve', lambda *_: 'ctrl+v')
        self.replace(guard, 'focused', lambda: None)
        self.replace(guard, 'field_tail', Mock(side_effect=AssertionError))
        offer = self.replace(guard, 'offer', Mock(return_value=False))
        first = self.launch('А')
        self.assertTrue(self.ready.wait(3))
        self.assertIs(guard.paste(object(), 'Б', {'address': 'test'}), False)
        offer.assert_called_once_with('Б')
        self.resume.set()
        self.join(first)
        self.check_copy('Б')

    def test_write_during_first_add(self):
        add = recall.recent.add

        def delayed(text, expires_at=None):
            if text == 'А':
                self.pause()
            add(text, expires_at)

        self.replace(recall.recent, 'add', delayed)
        first = self.launch('А')
        self.assertTrue(self.ready.wait(3))
        second = self.launch('Б')
        self.assertTrue(getattr(recall, 'state_lock', recall.startup).contended.wait(3))
        self.resume.set()
        self.join(first)
        self.join(second)
        self.check_copy('Б')

    def test_early_accept_error(self):
        self.failure = 'accept'

        def start():
            self.assertTrue(self.start())
            self.assertTrue(recall.startup.contended.wait(3))
            self.assertNotEqual(self.listeners[0][0].fileno(), -1)
            return True

        self.replace(recall, '_start_server', start)
        self.join(self.launch('А'))
        server, worker = self.listeners[0]
        self.join(worker)
        self.assertEqual(recall.startup.published[0], (True, 'А'))
        self.assertEqual(server.fileno(), -1)
        self.check_restart()

    def test_start_returns_false(self):
        def start():
            self.pause()
            return False

        self.replace(recall, '_start_server', start)
        self.failed_start()

    def test_close_raises_after_bind_failure(self):
        self.failure = 'bind'
        self.failed_start()

    def failed_start(self):
        first = self.launch('А')
        self.assertTrue(self.ready.wait(3))
        self.join(self.launch('Б'))
        self.resume.set()
        first.join(6)
        if self.failure:
            self.assertEqual(len(self.errors), 1)
            error = self.errors.pop()
            self.assertIsInstance(error, OSError)
            self.assertEqual(str(error), 'close')
        self.join(first)
        self.check_restart()
