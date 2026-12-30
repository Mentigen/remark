import json
import socket
import tempfile
import unittest
from threading import Thread
from pathlib import Path
from unittest.mock import patch

from panel import status_feed


class PreviewRestart(unittest.TestCase):
    def test_restart_resets_poll_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            endpoint = str(path / 'remark-replay.sock')
            state = path / 'visualizer_state'
            state.write_text('recording')
            frames = []
            requests = []
            ticks = iter([(50, 'idle'), (100, 'recording'), (349, 'recording'),
                          (350, 'recording'), (600, 'recording'), (850, 'recording')])
            now = 0

            def advance(*args):
                nonlocal now
                now, phase = next(ticks)
                state.write_text(phase)

            def emit(line, **kwargs):
                frames.append(json.loads(line))

            def serve():
                with server:
                    for answer in ('А', 'Б', 'В'):
                        client, _ = server.accept()
                        with client:
                            requests.append((now, client.recv(32)))
                            if answer == 'В':
                                server.close()
                            client.sendall(answer.encode())

            server = socket.socket(socket.AF_UNIX)
            server.bind(endpoint)
            server.listen()
            server.settimeout(1)
            worker = Thread(target=serve)
            worker.start()
            try:
                with patch.object(status_feed.time, 'monotonic', lambda: now / 1000), \
                     patch.object(status_feed.time, 'sleep', advance), \
                     patch.object(status_feed.IdleWatch, 'wait', advance), \
                     patch.object(status_feed, 'print', emit):
                    with self.assertRaises(StopIteration):
                        status_feed.run(path)
            finally:
                worker.join()

            self.assertEqual(frames[0]['preview'], 'А')
            self.assertEqual(frames[1]['phase'], 'idle')
            self.assertEqual(frames[2]['preview'], 'Б')
            self.assertEqual(requests, [(ms, b'preview') for ms in (0, 100, 350)])
            self.assertEqual(frames[-1]['preview'], '')
