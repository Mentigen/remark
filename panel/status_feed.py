"""Read the native OSD protocol without claiming its PID or reading transcripts."""
import ctypes
import select
import socket
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time


def read(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return ''


def mic_error_remaining(path):
    try:
        age = time.time() - (path / '.mic_zero_volume').stat().st_mtime
    except OSError:
        return 0
    return 5 - age if 0 <= age < 5 else 0


def sample(path):
    state = read(path / 'visualizer_state')
    if state not in ('recording', 'processing'):
        state = 'recording' if read(path / 'recording_status').lower() == 'true' else 'idle'
    if state == 'idle' and mic_error_remaining(path):
        state = 'mic_error'
    level = 0.
    bars = []
    if state == "recording":
        feed = path / "mic_osd_level_feed"
        try:
            if time.time() - feed.stat().st_mtime < 0.5:
                values = [float(x) for x in read(feed).split()]
                if values and all(map(math.isfinite, values)):
                    level = min(1., max(0., values[0]))
                    samples = values[1:]
                    if len(samples) >= 13 and level > .006:
                        # Each bucket carries raw RMS; the first value has 10x display gain.
                        for i in range(13):
                            group = samples[i*len(samples)//13:(i+1)*len(samples)//13]
                            bars.append(round(min(1., 10 * math.sqrt(sum(x*x for x in group)/len(group))), 5))
        except (ValueError, OSError):
            pass
    return {"phase": state, "level": round(level, 6), "bars": bars}


class IdleWatch:
    """Block until a status file changes; retry lost watches after suspend."""
    def __init__(self, path):
        self.path = path
        self.fd = -1
        self.lib = ctypes.CDLL(None)

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def arm(self):
        if self.fd < 0 and sys.platform == 'linux':
            self.fd = self.lib.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
            # CLOSE_WRITE, MOVED_TO, CREATE, DELETE, DELETE_SELF, MOVE_SELF
            if self.fd >= 0 and self.lib.inotify_add_watch(
                    self.fd, os.fsencode(self.path), 0x0f88) < 0:
                self.close()

    def wait(self, timeout=1):
        if self.fd < 0:
            time.sleep(min(.1, timeout))
        elif select.select([self.fd], [], [], timeout)[0]:
            self.close()


def run(path, simulated=False):
    watch = IdleWatch(path)
    previous = None
    seen = set()
    preview = ''
    refresh = 0
    for i in range(145) if simulated else iter(int, 1):
        if simulated:
            phase = 'recording' if 7 <= i < 86 else 'processing' if 86 <= i < 118 else 'idle'
            (path / 'visualizer_state').write_text(phase)
            (path / 'recording_status').write_text('true' if phase == 'recording' else 'false')
            rms = 0.0 if i < 29 or i >= 68 else min(0.70, (i - 29) * 0.025)
            (path / 'mic_osd_level_feed').write_text(' '.join([f'{rms:.6f}', *(f'{rms*(.055+.045*math.sin(j*.5+i*.35)):.6f}' for j in range(32))]))
        if not simulated:
            watch.arm()
        frame = sample(path)
        if frame['phase'] == 'recording':
            if time.monotonic() >= refresh:
                refresh = time.monotonic() + .25
                try:
                    with socket.socket(socket.AF_UNIX) as sock:
                        sock.settimeout(.015)
                        sock.connect(str(path/'remark-replay.sock'))
                        sock.sendall(b'preview')
                        preview = sock.recv(1024).decode()
                except (OSError, UnicodeError):
                    preview = ''
            frame['preview'] = preview
        else:
            preview = ''
            refresh = 0
        seen.add(frame['phase'])
        if frame != previous:
            print(json.dumps(frame), flush=True)
            previous = frame
        if not simulated and frame['phase'] in ('idle', 'processing'):
            watch.wait()
        elif not simulated and frame['phase'] == 'mic_error':
            remaining = mic_error_remaining(path)
            if remaining > 0:
                watch.wait(min(1, remaining))
        else:
            time.sleep(1/30)
    assert seen == {'recording', 'processing', 'idle'}


if __name__ == '__main__':
    if sys.argv[1:] == ['--simulate']:
        with tempfile.TemporaryDirectory(prefix='remark-status-') as temp:
            run(Path(temp), True)
    elif not sys.argv[1:]:
        run(Path(os.environ['XDG_RUNTIME_DIR']) / 'hyprwhspr')
    else:
        raise SystemExit('usage: status_feed.py [--simulate]')
