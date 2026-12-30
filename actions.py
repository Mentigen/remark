"""Explicit cancel and short-lived replay. No audio files or text in arguments."""
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import threading
import time


def runtime():
    return Path(os.environ['XDG_RUNTIME_DIR'])/'hyprwhspr'


def cancel():
    path = runtime()/'recording_control'
    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if stat.S_ISFIFO(info.st_mode) and info.st_uid == os.getuid():
            os.write(fd, b'cancel\n')
            return True
        return False
    finally:
        os.close(fd)


def _now():
    if hasattr(time, 'CLOCK_BOOTTIME'):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Replay:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.timer = None
        self.server = None
        self.preview = ""

    def clear(self):
        with self.lock:
            self.data = None
            self.preview = ""
            if self.timer:
                self.timer.cancel()

    def keep(self, audio, rate, seconds=60):
        self.clear()
        if len(audio) > 60*rate:
            return
        with self.lock:
            self.data = (_now()+seconds, audio.copy(), rate)
            self.timer = threading.Timer(seconds, self.expire)
            self.timer.daemon = True
            try:
                self.timer.start()
            except RuntimeError:
                self.data = None
                self.timer = None

    def expire(self):
        with self.lock:
            if self.data and self.data[0] <= _now():
                self.data = None

    def serve(self):
        if self.server:
            return
        sock = socket.socket(socket.AF_UNIX)
        path = runtime()/'remark-replay.sock'
        path.unlink(missing_ok=True)
        sock.bind(str(path))
        path.chmod(0o600)
        sock.listen(1)
        self.server = sock
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            conn, _ = self.server.accept()
            with conn:
                conn.settimeout(2)
                try:
                    command = conn.recv(16)
                    if command == b'preview':
                        conn.sendall(self.preview[-140:].encode())
                        continue
                    if command != b'replay':
                        continue
                    self._send_replay(conn)
                except OSError:
                    pass

    def _send_replay(self, conn):
        self.expire()
        with self.lock:
            if self.data:
                deadline, audio, rate = self.data
                packet = rate.to_bytes(4, 'big') + audio.astype('<f4').tobytes()
                if deadline <= _now():
                    self.data = None
                    return
                conn.sendall(packet)


recent = Replay()


def retain(audio, rate):
    from formatting import settings
    if settings().get('replay') is True:
        try:
            recent.serve()
            recent.keep(audio, rate)
        except OSError:
            recent.clear()


def replay(model):
    from formatting import clean_unknown
    import numpy as np
    os.environ["HF_HUB_OFFLINE"] = "1"
    import onnx_asr
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(runtime()/'remark-replay.sock'))
        sock.sendall(b'replay')
        data = sock.makefile('rb').read(24*1024*1024)
    if len(data) < 8:
        raise SystemExit('No recent recording')
    engine = onnx_asr.load_model(model, quantization='int8')
    text = engine.recognize(np.frombuffer(data[4:], dtype='<f4'), sample_rate=int.from_bytes(data[:4], 'big'))
    del data
    text = clean_unknown(text)
    if text and subprocess.run(['zenity','--text-info','--title=Remark','--ok-label=Скопировать'],
                               input=text.encode()).returncode == 0:
        subprocess.run(['wl-copy'], input=text.encode(), check=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['cancel']:
        sys.exit(0 if cancel() else 1)
    if sys.argv[1:2] == ['replay']:
        replay(sys.argv[2] if len(sys.argv)>2 else 'nemo-parakeet-tdt-0.6b-v3')
    else:
        raise SystemExit('Expected cancel or replay [cached-model]')
