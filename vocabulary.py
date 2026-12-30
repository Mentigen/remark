"""Transfer vocabulary only, never application settings or history."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

if os.name == 'nt':
    import msvcrt
else:
    import fcntl


MAX_FILE_BYTES = 1 << 20


class DuplicateKeyConflict(ValueError):
    pass


def import_pairs(pairs):
    words = {}
    for key, value in pairs:
        if key in words and (type(words[key]) is not type(value)
                             or not same_preferences(words[key], value)):
            raise DuplicateKeyConflict('Conflict: review vocabulary before importing')
        words[key] = value
    return words


def load(path, *, object_pairs_hook=None):
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError('File exceeds 1 MiB')
    try:
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=object_pairs_hook)
    except RecursionError as exc:
        raise ValueError('JSON nesting too deep') from exc
    if not isinstance(data, dict):
        raise ValueError('Expected an object')
    return data


def validate(data):
    if not isinstance(data, dict) or len(data) > 2000:
        raise ValueError('Invalid vocabulary')
    for key, value in data.items():
        for item in (key, value):
            if not isinstance(item, str) or not item.strip() or len(item) > 256 or not item.isprintable():
                raise ValueError('Invalid term')
    return data


def merge(current, incoming):
    known = import_pairs((key.lower(), value) for key, value in validate(current).items())
    result = dict(current)
    for key, value in validate(incoming).items():
        if key.lower() in known:
            if known[key.lower()] != value:
                raise ValueError('Conflict: review vocabulary before importing')
        else:
            known[key.lower()] = value
            result[key] = value
    return validate(result)


def serialize(data):
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(payload) > MAX_FILE_BYTES:
        raise ValueError('File exceeds 1 MiB')
    return payload


def write(path, data):
    payload = serialize(data)
    with path.open('xb') as f:
        f.write(payload)


def send(words, peer):
    send_file(validate(words), peer, 'remark-vocabulary.json')


def send_file(data, peer, name):
    if name not in ("remark-profile.json", "remark-vocabulary.json"):
        raise ValueError("Invalid export name")
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]*', peer):
        raise ValueError('Expected a paired device alias')
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)/name
        write(path, data)
        subprocess.run(['cdms', 'cp', str(path), peer + ':' + path.name], check=True, timeout=30)


def suggest(old, corrected):
    from difflib import SequenceMatcher
    before, after = old.split(), corrected.split()
    if max(len(before), len(after)) > 150:
        return {}
    changes = [r for r in SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
               if r[0] != 'equal']
    if len(changes) != 1:
        return {}
    op, a, b, x, y = changes[0]
    if op != 'replace' or max(b-a, y-x) > 4:
        return {}
    pair = [' '.join(t).strip('.,!?;:') for t in (before[a:b], after[x:y])]
    if pair[0] == pair[1] or not all(v and any(c.isalpha() for c in v) for v in pair):
        return {}
    return validate({pair[0]: pair[1]})


@contextmanager
def preferences_lock(path):
    # The preferences inode changes on replace. Keep the lock file stable.
    with path.with_name(path.name + '.lock').open('a+b') as lock:
        lock.seek(0)
        deadline = time.monotonic() + 1
        while True:
            try:
                if os.name == 'nt':
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError) as error:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Preferences busy, try again') from error
                time.sleep(0.025)
        yield


def same_preferences(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            same_preferences(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            same_preferences(a, b) for a, b in zip(left, right)
        )
    # JSON booleans are distinct from numbers, even though True == 1 in Python.
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    return left == right


class PreferencesChanged(ValueError):
    pass


def save(path, data, original, *, existed):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        tmp = Path(d)/'preferences.json'
        write(tmp, data)
        load(tmp)
        with preferences_lock(path):
            exists_now = path.exists()
            if exists_now != existed:
                raise PreferencesChanged('Preferences changed, reopen settings')
            current = load(path, object_pairs_hook=import_pairs) if exists_now else {}
            if not same_preferences(current, original):
                raise PreferencesChanged('Preferences changed, reopen settings')
            if exists_now:
                backup = path.with_suffix('.json.bak')
                copy = Path(d)/'backup'
                write(copy, original)
                copy.replace(backup)
            tmp.replace(path)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--learn', action='store_true')
    group.add_argument('--send', metavar='PEER')
    group.add_argument('--merge', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    path = Path(os.getenv('XDG_CONFIG_HOME') or Path.home()/'.config')/'remark-linux'/'preferences.json'
    hook = import_pairs if args.merge or args.learn else None
    existed = path.exists()
    data = load(path, object_pairs_hook=hook) if existed else {}
    words = validate(data.get('vocabulary', {}))
    if args.send:
        print(f'{len(words)} terms for {args.send}')
        if args.apply and words:
            send(words, args.send)
        return
    if args.learn:
        old = input('Before: ')
        corrected = input('After: ')
        incoming = suggest(old, corrected)
        if not incoming:
            raise SystemExit('Expected one short correction')
        print(incoming)
        if not args.apply or input('Save? [y/N] ') != 'y':
            return
    else:
        incoming = load(args.merge, object_pairs_hook=import_pairs)
    result = merge(words, incoming)
    updated = dict(data, vocabulary=result)
    if args.apply and result != words:
        save(path, updated, data, existed=existed)
    else:
        serialize(updated)
    print(f'{len(result)-len(words)} new terms')


if __name__ == '__main__':
    main()
