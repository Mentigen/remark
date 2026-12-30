import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import vocabulary as vocab


class Vocabulary(unittest.TestCase):
    def test_send_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, XDG_CONFIG_HOME=root):
            prefs = Path(root) / 'remark-linux' / 'preferences.json'
            prefs.parent.mkdir()
            self.addCleanup(os.umask, os.umask(0o077))
            for section in ('vocabulary', 'other'):
                for first, last in [('А', 'Б'), ('Б', 'А'), ('А', 'А')]:
                    for flags in ([], ['--apply']):
                        with self.subTest(section=section, first=first, last=last, flags=flags):
                            data = {section: {'API': first}, 'vocabulary': {'API': first}}
                            raw = json.dumps(data, ensure_ascii=False)
                            prefs.write_text(raw.replace('}', f', "API": "{last}"}}', 1), encoding='utf-8')
                            argv = ['vocabulary.py', '--send', 'test-peer', *flags]
                            with patch.object(sys, 'argv', argv), patch.object(vocab, 'send') as send, \
                                    patch('sys.stdout', new_callable=io.StringIO) as output:
                                if first != last:
                                    with self.assertRaises(vocab.DuplicateKeyConflict):
                                        vocab.main()
                                    self.assertEqual(output.getvalue(), '')
                                else:
                                    vocab.main()
                                if first == last and flags:
                                    send.assert_called_once_with({'API': first}, 'test-peer')
                                else:
                                    send.assert_not_called()

    def test_merge_preferences_size_limit(self):
        def encode(data):
            return json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

        current = {f'a{i:03}': 'я' * 256 for i in range(1000)}
        incoming = {f'b{i:03}': 'я' * 256 for i in range(1000)}
        merged = {**current, **incoming}
        space = (1 << 20) - len(encode({'vocabulary': merged, 'padding': ''}))
        with tempfile.TemporaryDirectory() as root:
            prefs = Path(root) / 'remark-linux' / 'preferences.json'
            prefs.parent.mkdir()
            backup = prefs.with_suffix('.json.bak')
            previous = b'{"vocabulary":{}}'
            source = Path(root) / 'import.json'
            source.write_bytes(encode(incoming))
            for extra in (1, 0):
                padding = 'x' * (space + extra)
                original = encode({'vocabulary': current, 'padding': padding})
                expected = encode({'vocabulary': merged, 'padding': padding})
                prefs.write_bytes(original)
                backup.write_bytes(previous)
                for flags in ([], ['--apply']):
                    with self.subTest(extra=extra, flags=flags):
                        result = subprocess.run(
                            [sys.executable, vocab.__file__, '--merge', str(source), *flags],
                            env=dict(os.environ, XDG_CONFIG_HOME=root), capture_output=True, text=True,
                        )
                        if extra:
                            self.assertNotEqual(result.returncode, 0)
                            self.assertIn('File exceeds 1 MiB', result.stderr)
                            self.assertNotIn('new terms', result.stdout)
                        else:
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(result.stdout.strip(), '1000 new terms')
                        applied = flags and not extra
                        self.assertEqual(prefs.read_bytes(), expected if applied else original)
                        self.assertEqual(backup.read_bytes(), original if applied else previous)

    def test_merge_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as root:
            prefs = Path(root) / 'remark-linux' / 'preferences.json'
            prefs.parent.mkdir()
            backup = prefs.with_suffix('.json.bak')
            source = Path(root) / 'import.json'
            for content, flags in [
                ('{"код":"A","код":"B"}', []),
                ('{"код":"A","код":"B"}', ['--apply']),
                ('{"код":"A","КОД":"B"}', ['--apply']),
                ('{"код":"A","код":"A"}', ['--apply']),
            ]:
                with self.subTest(content=content, flags=flags):
                    original = b'{"vocabulary":{}}\n'
                    previous = b'{"vocabulary":{"old":"X"}}'
                    prefs.write_bytes(original)
                    backup.write_bytes(previous)
                    source.write_text(content, encoding='utf-8')
                    result = subprocess.run(
                        [sys.executable, vocab.__file__, '--merge', str(source), *flags],
                        env=dict(os.environ, XDG_CONFIG_HOME=root), capture_output=True, text=True,
                    )
                    if '"B"' in content:
                        self.assertEqual(prefs.read_bytes(), original)
                        self.assertEqual(backup.read_bytes(), previous)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('Conflict', result.stderr)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(prefs.read_bytes())['vocabulary'], {'код': 'A'})

    def test_conflict(self):
        self.assertEqual(vocab.merge({'a':'A'}, {'b':'B'}), {'a':'A','b':'B'})
        for invalid in [{'A':'B'}, {'a':'x\n'}, {'apps':{}}]:
            with self.assertRaises(ValueError):
                vocab.merge({'a':'A'}, invalid)

    def test_transfer(self):
        def inspect(command, check, timeout):
            self.assertEqual(timeout, 30)
            self.assertEqual(command[:2], ['cdms','cp'])
            self.assertEqual(vocab.load(Path(command[2])), {'term':'replacement'})
            self.assertEqual(command[3], 'peer:remark-vocabulary.json')
        with patch.object(vocab.subprocess, 'run', side_effect=inspect):
            vocab.send({'term':'replacement'}, 'peer')
            with self.assertRaises(ValueError):
                vocab.send({}, '--option')

class Correction(unittest.TestCase):
    def test_confirm_single_change(self):
        from vocabulary import suggest
        self.assertEqual(suggest('Делаю пул реквест.', 'Делаю pull request.'), {'пул реквест':'pull request'})
        for a,b in [('1','2'), ('начало','начало конец'), ('a b c','d b e')]:
            self.assertFalse(suggest(a,b))
