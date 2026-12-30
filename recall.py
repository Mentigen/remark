"""Optional short-lived recall. No transcripts in files, arguments or notifications."""
from collections import deque
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time


def endpoint():
    return str(Path(os.environ['XDG_RUNTIME_DIR']) / 'hyprwhspr' / 'remark-recall.sock')


def _now():
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Recent:
    def __init__(self, limit=1, ttl=300):
        self.items = deque(maxlen=limit)
        self.ttl = ttl
        self.lock = threading.Lock()

    def _expire_locked(self, now):
        for index in reversed(range(len(self.items))):
            if self.items[index][0] <= now:
                del self.items[index]

    def add(self, text, expires_at=None):
        with self.lock:
            now = _now()
            self._expire_locked(now)
            if expires_at is None:
                expires_at = now + self.ttl
            if expires_at > now:
                self.items.appendleft((expires_at, text))

    def get(self, index=0):
        with self.lock:
            self._expire_locked(_now())
            return self.items[index][1] if 0 <= index < len(self.items) else None


    def clear(self):
        with self.lock:
            self.items.clear()


def history_size():
    try:
        return max(1, min(20, int(os.getenv('REMARK_HISTORY', '1'))))
    except ValueError:
        return 1


recent = Recent(limit=history_size())
# When nested, acquire startup, then state_lock, then Recent.lock.
startup = threading.Lock()
state_lock = threading.Lock()
running = False
starting = False
pending = None


def _copy_recent(index):
    text = recent.get(index)
    if not text:
        return b'empty'
    subprocess.run(['wl-copy'], input=text.encode(), check=True, timeout=3)
    return b'ok'


def _expire_recent(stop):
    while not stop.wait(0.5):
        recent.get()


def serve(server, cleanup=None):
    global running, starting, pending
    try:
        _serve(server)
    finally:
        if cleanup is not None:
            stop, worker = cleanup
            stop.set()
            worker.join()
        with startup:
            try:
                server.close()
            except OSError:
                pass
            with state_lock:
                recent.clear()
                running = False
                starting = False
                pending = None


def _serve(server):
    server.settimeout(1)
    while True:
        recent.get()
        try:
            client, _ = server.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        with client:
            client.settimeout(1)
            try:
                command = client.makefile('rb').readline(33)
                if len(command) > 32:
                    continue
                command = command.strip()
                if command == b'clear':
                    with state_lock:
                        recent.clear()
                        if pending is not None:
                            pending.clear()
                    client.sendall(b'ok')
                    continue
                if not command.isdigit():
                    continue
                client.sendall(_copy_recent(int(command) - 1))
            except (OSError, subprocess.SubprocessError):
                continue


def remember(text):
    global running, starting, pending
    if os.getenv('REMARK_RECALL') != '1':
        return
    expires_at = _now() + recent.ttl
    with state_lock:
        if running:
            recent.add(text, expires_at)
            return
        if pending is None:
            pending = deque(maxlen=recent.items.maxlen)
        pending.append((text, expires_at))
        if starting:
            return
        starting = True

    # Let other callers queue results while the socket is being opened.
    with startup:
        started = False
        try:
            started = _start_server()
        finally:
            with state_lock:
                try:
                    if started:
                        for entry, deadline in pending:
                            recent.add(entry, deadline)
                        running = True
                finally:
                    pending = None
                    starting = False


def _start_server():
    server = None
    stop = threading.Event()
    worker = threading.Thread(target=_expire_recent, args=(stop,), daemon=True)
    try:
        server = socket.socket(socket.AF_UNIX)
        path = Path(endpoint())
        path.unlink(missing_ok=True)
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(2)
        worker.start()
        threading.Thread(target=serve, args=(server, (stop, worker)), daemon=True).start()
        return True
    except (OSError, RuntimeError):
        stop.set()
        if worker.is_alive():
            worker.join()
        recent.clear()
        if server is not None:
            server.close()
        return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Copy a recent result, newest first')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--copy', type=int, default=1, choices=range(1, 21))
    group.add_argument('--clear', action='store_true')
    args = parser.parse_args()
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(endpoint())
            client.sendall(b'clear\n' if args.clear else f'{args.copy}\n'.encode())
            if client.recv(16) != b'ok':
                sys.exit('No recent result')
    except OSError:
        sys.exit('Recall unavailable')
