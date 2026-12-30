import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from portable import import_profile
import vocabulary as vocab


class VocabularyImport(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.path = root / 'remark-linux' / 'preferences.json'
        self.path.parent.mkdir()
        self.backup = self.path.with_suffix('.json.bak')
        self.incoming = root / 'incoming.json'
        self.incoming.write_text('{"Api":"Б","SDK":"В"}', encoding='utf-8')
        self.env = dict(os.environ, XDG_CONFIG_HOME=str(root))

    def run_cli(self, *args, answers='', apply=True):
        if apply:
            args = (*args, '--apply')
        return subprocess.run(
            [sys.executable, '-X', 'utf8', vocab.__file__, *args],
            env=self.env, input=answers, capture_output=True, encoding='utf-8',
        )

    def test_duplicate_local_terms_on_merge(self):
        self.incoming.write_text('{"sdk":"В"}', encoding='utf-8')
        for second in ('Б', 'А'):
            original = ('{"vocabulary":{"api":"А","api":"' + second + '"}}').encode()
            self.path.write_bytes(original)
            self.backup.write_bytes(b'{}')
            for apply in (False, True):
                with self.subTest(second=second, apply=apply):
                    result = self.run_cli('--merge', self.incoming, apply=apply)
                    if second == 'Б':
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('Conflict', result.stderr)
                        self.assertNotIn('new terms', result.stdout)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), '1 new terms')
                        if apply:
                            self.assertEqual(vocab.load(self.path)['vocabulary'], {'api': 'А', 'sdk': 'В'})
                            continue
                    self.assertEqual(self.path.read_bytes(), original)
                    self.assertEqual(self.backup.read_bytes(), b'{}')

    def test_duplicate_local_terms_on_learn(self):
        for second in ('Б', 'А'):
            original = ('{"vocabulary":{"код":"А","код":"' + second + '"}}').encode()
            for apply in (False, True):
                with self.subTest(second=second, apply=apply):
                    self.path.write_bytes(original)
                    self.backup.write_bytes(b'{}')
                    result = self.run_cli('--learn', answers='тест\nTest\ny\n', apply=apply)
                    if second == 'Б':
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('Conflict: review vocabulary before importing', result.stderr)
                        self.assertNotIn('Before:', result.stdout)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertIn("{'тест': 'Test'}", result.stdout)
                        if apply:
                            self.assertIn('1 new terms', result.stdout)
                            self.assertEqual(vocab.load(self.path)['vocabulary'], {'код': 'А', 'тест': 'Test'})
                            continue
                    self.assertEqual(self.path.read_bytes(), original)
                    self.assertEqual(self.backup.read_bytes(), b'{}')

    def test_saved_conflict(self):
        for words in ({'API': 'А', 'api': 'Б'}, {'api': 'Б', 'API': 'А'}):
            for args in (('--merge', self.incoming), ('--learn',)):
                with self.subTest(words=words, args=args):
                    original = json.dumps({'vocabulary': words}).encode()
                    self.path.write_bytes(original)
                    self.backup.write_bytes(b'{}')
                    result = self.run_cli(*args, answers='SDK\nВ\ny\n')
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('Conflict', result.stderr)
                    self.assertEqual(self.path.read_bytes(), original)
                    self.assertEqual(self.backup.read_bytes(), b'{}')

    def test_profile_import_preserves_external_number_change(self):
        self.path.write_bytes(b'{"custom":1}')
        self.backup.write_bytes(b'{}')
        original = vocab.load(self.path)
        profile = {'version': 1, 'options': {'commands': True}, 'vocabulary': {}}
        updated = import_profile(original, profile)

        self.path.write_bytes(b'{"custom":1.0}')
        with self.assertRaises(vocab.PreferencesChanged):
            vocab.save(self.path, updated, original, existed=True)
        self.assertEqual(self.path.read_bytes(), b'{"custom":1.0}')
        self.assertEqual(self.backup.read_bytes(), b'{}')

        self.path.write_bytes(b'{"custom":1}')
        vocab.save(self.path, updated, original, existed=True)
        saved = vocab.load(self.path)
        self.assertIs(saved['commands'], True)
        self.assertIs(type(saved['custom']), int)
        backup = vocab.load(self.backup)
        self.assertEqual(backup, {'custom': 1})
        self.assertIs(type(backup['custom']), int)

    def test_profile_conflict(self):
        config = {'technical': False, 'vocabulary': {'API': 'А', 'api': 'Б'}}
        original = json.dumps(config)
        profile = {'version': 1, 'options': {'technical': True}, 'vocabulary': {'SDK': 'В'}}
        with self.assertRaisesRegex(ValueError, 'Conflict'):
            import_profile(config, profile)
        self.assertEqual(json.dumps(config), original)

    def test_matching_replacements(self):
        words = {'API': 'Б', 'api': 'Б'}
        self.path.write_text(json.dumps({'vocabulary': words}), encoding='utf-8')
        for count in (1, 0):
            result = self.run_cli('--merge', self.incoming)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f'{count} new terms', result.stdout)
            self.assertEqual(vocab.load(self.path)['vocabulary'], {**words, 'SDK': 'В'})
            self.assertEqual(vocab.load(self.backup)['vocabulary'], words)


def worker(path, incoming, ready, resume, leader, results):
    original = vocab.load(path)
    updated = vocab.merge(original['vocabulary'], incoming)
    replace = Path.replace

    def pause(source, target):
        if leader and target == path:
            ready.set()
            if not resume.wait(10):
                raise TimeoutError('Paused writer')
        return replace(source, target)

    def wait_for_lock(delay):
        ready.set()
        if not resume.wait(10):
            raise TimeoutError('Waiting for first writer')

    try:
        with patch.object(Path, 'replace', pause), patch('time.sleep', wait_for_lock):
            vocab.save(path, {'vocabulary': updated}, original, existed=True)
    except ValueError as error:
        results.put(str(error))
    else:
        results.put('saved')
        ready.set()


class VocabularySave(unittest.TestCase):
    def test_merge_empty_preferences_existence(self):
        for existed in (True, False):
            for exists_now in (False, True):
                with self.subTest(existed=existed, exists_now=exists_now), tempfile.TemporaryDirectory() as root:
                    path = Path(root) / 'remark-linux' / 'preferences.json'
                    path.parent.mkdir()
                    if existed:
                        path.write_bytes(b'{}')
                    backup = path.with_suffix('.json.bak')
                    backup.write_bytes(b'previous backup')
                    incoming = Path(root) / 'incoming.json'
                    words = {'тест': 'Тест'}
                    vocab.write(incoming, words)
                    load = vocab.load

                    def load_and_change(source, **kwargs):
                        data = load(source, **kwargs)
                        if source == incoming and existed != exists_now:
                            if exists_now:
                                path.write_bytes(b'{}')
                            else:
                                path.unlink()
                        return data

                    with patch.dict(os.environ, XDG_CONFIG_HOME=root), \
                            patch.object(sys, 'argv', ['vocabulary', '--merge', str(incoming), '--apply']), \
                            patch.object(vocab, 'load', load_and_change):
                        if existed != exists_now:
                            with self.assertRaises(vocab.PreferencesChanged):
                                vocab.main()
                            self.assertEqual(path.exists(), exists_now)
                            if exists_now:
                                self.assertEqual(path.read_bytes(), b'{}')
                        else:
                            vocab.main()
                            self.assertEqual(load(path)['vocabulary'], words)
                    self.assertEqual(backup.read_bytes(), b'{}' if existed and exists_now else b'previous backup')

    def test_duplicate_keys_during_save(self):
        for first in ('Б', 'А'):
            with self.subTest(first=first), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'settings.json'
                backup = path.with_suffix('.json.bak')
                path.write_text('{"vocabulary":{"api":"А"}}', encoding='utf-8')
                original = vocab.load(path)
                updated = vocab.merge(original['vocabulary'], {'sdk': 'В'})
                backup.write_bytes(b'{"previous":true}')
                raw = ('{"vocabulary":{"api":"' + first + '","api":"А"}}').encode()
                path.write_bytes(raw)

                if first == 'Б':
                    with self.assertRaisesRegex(ValueError, 'Conflict'):
                        vocab.save(path, {'vocabulary': updated}, original, existed=True)
                    self.assertEqual(path.read_bytes(), raw)
                    self.assertEqual(backup.read_bytes(), b'{"previous":true}')
                else:
                    vocab.save(path, {'vocabulary': updated}, original, existed=True)
                    self.assertEqual(vocab.load(path), {'vocabulary': {'api': 'А', 'sdk': 'В'}})
                    self.assertEqual(vocab.load(backup), original)

    def test_duplicate_boolean_and_number_during_save(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            backup = path.with_suffix('.json.bak')
            original = {'technical': 1}
            raw = b'{"technical":true,"technical":1}'
            path.write_bytes(raw)
            backup.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'Conflict'):
                vocab.save(path, {'technical': False}, original, existed=True)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(backup.read_bytes(), b'{}')

    def test_boolean_changed_to_number(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            backup = path.with_suffix('.json.bak')
            vocab.write(path, {'technical': True, 'vocabulary': {}})
            original = vocab.load(path)
            vocab.save(path, dict(original, technical=1), original, existed=True)
            saved = path.read_bytes(), backup.read_bytes()
            updated = vocab.merge(original['vocabulary'], {'код': 'Code'})
            with self.assertRaisesRegex(ValueError, '^Preferences changed, reopen settings$'):
                vocab.save(path, dict(original, vocabulary=updated), original, existed=True)
            self.assertEqual((path.read_bytes(), backup.read_bytes()), saved)

            current = vocab.load(path)
            vocab.save(path, dict(current, vocabulary=updated), current, existed=True)
            result = vocab.load(path)
            self.assertIs(type(result['technical']), int)
            self.assertEqual(result, {'technical': 1, 'vocabulary': {'код': 'Code'}})

    def test_equivalent_preferences(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            for number in (1, 1.0):
                original = {'technical': number, 'vocabulary': {}}
                path.unlink(missing_ok=True)
                vocab.write(path, {'vocabulary': {}, 'technical': number})
                vocab.save(path, original, original, existed=True)

    def test_concurrent_import(self):
        ctx = multiprocessing.get_context('spawn')
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            original = {'vocabulary': {}}
            vocab.write(path, original)
            first, second = {'код': 'Code'}, {'тест': 'Test'}
            paused, attempted, resume = ctx.Event(), ctx.Event(), ctx.Event()
            results = ctx.Queue()
            a = ctx.Process(target=worker, args=(path, first, paused, resume, True, results))
            b = ctx.Process(target=worker, args=(path, second, attempted, resume, False, results))
            a.start()
            try:
                self.assertTrue(paused.wait(10))
                b.start()
                self.assertTrue(attempted.wait(10))
            finally:
                resume.set()
                for process in (a, b):
                    if process.pid:
                        process.join(10)
                        if process.is_alive():
                            process.kill()
                            process.join()
            self.assertEqual((a.exitcode, b.exitcode), (0, 0))
            self.assertCountEqual([results.get(timeout=2) for _ in range(2)],
                                  ['saved', 'Preferences changed, reopen settings'])
            self.assertEqual(vocab.load(path.with_suffix('.json.bak')), original)
            current = vocab.load(path)
            self.assertEqual(current, {'vocabulary': first})
            merged = vocab.merge(current['vocabulary'], second)
            vocab.save(path, {'vocabulary': merged}, current, existed=True)
            self.assertEqual(vocab.load(path)['vocabulary'], {**first, **second})

    def test_busy_timeout(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            with vocab.preferences_lock(path):
                with self.assertRaisesRegex(TimeoutError, 'Preferences busy'):
                    vocab.save(path, {'vocabulary': {}}, {}, existed=False)

    def test_retry_after_replace_error(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'preferences.json'
            with patch.object(Path, 'replace', side_effect=OSError):
                with self.assertRaises(OSError):
                    vocab.save(path, {'vocabulary': {}}, {}, existed=False)
            vocab.save(path, {'vocabulary': {}}, {}, existed=False)
