import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import edit_selection as edit


class Editing(unittest.TestCase):
    def test_invalid_selection_utf8(self):
        script = (
            'import edit_selection as edit\n'
            'edit.subprocess.check_output = lambda *args, **kwargs: b"\\xff"\n'
            'def unexpected(*args): raise AssertionError("Unexpected generation or preview")\n'
            'edit.generate = edit.preview = unexpected\n'
            'edit.main()'
        )
        with tempfile.TemporaryDirectory() as directory:
            for args in ([], ['--model', 'test']):
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, '-c', script, *args], cwd=directory,
                        env={'PYTHONPATH': str(Path(edit.__file__).resolve().parent), 'PYTHONUTF8': '1'},
                        capture_output=True, encoding='utf-8', timeout=10,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, 'Не удалось прочитать выделение в кодировке UTF-8. '
                                     'Скопируйте текст в редактор с поддержкой UTF-8 и выделите его заново\n')

    @patch('sys.argv', ['edit_selection.py'])
    @patch('edit_selection.subprocess.check_output', return_value='Привет Привет'.encode())
    @patch('edit_selection.preview')
    def test_utf8_selection_without_model(self, preview, read):
        edit.main()
        preview.assert_called_once_with('Привет Привет', 'Привет')

    @unittest.skipUnless(os.name == 'posix', 'Requires PATH-only command lookup')
    def test_missing_wl_paste(self):
        with tempfile.TemporaryDirectory() as directory:
            for args in ([], ['--model', 'test']):
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, str(Path(edit.__file__).resolve()), *args],
                        cwd=directory, env={'PATH': directory},
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, 'Команда wl-paste не найдена. Проверьте установку wl-clipboard и PATH\n')

    @unittest.skipUnless(os.name == 'posix', 'Requires POSIX execute permissions')
    def test_non_executable_wl_paste(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'wl-paste').touch(mode=0o600)
            result = subprocess.run(
                [sys.executable, str(Path(edit.__file__).resolve())],
                cwd=directory, env={'PATH': directory},
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stderr, 'Нет прав на запуск wl-paste. Проверьте права на выполнение команды\n')

    @unittest.skipUnless(os.name == 'posix', 'Requires executable scripts on PATH')
    def test_selection_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            paste = Path(directory) / 'wl-paste'
            paste.write_text(
                f'#!{sys.executable}\nimport time\ntime.sleep(5)\nprint("synthetic")\n'
            )
            paste.chmod(0o700)
            script = (
                'import edit_selection as edit\n'
                'def unexpected(*args): raise AssertionError("Unexpected generation or preview")\n'
                'edit.generate = edit.preview = unexpected\n'
                'edit.main()'
            )
            for args in ([], ['--model', 'test']):
                with self.subTest(args=args):
                    start = time.monotonic()
                    result = subprocess.run(
                        [sys.executable, '-c', script, *args], cwd=directory,
                        env={'PATH': directory, 'PYTHONPATH': str(Path(edit.__file__).resolve().parent)},
                        capture_output=True, text=True, timeout=8,
                    )
                    elapsed = time.monotonic() - start
                    self.assertGreaterEqual(elapsed, 2.9)
                    self.assertLess(elapsed, 5)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, 'За 3 секунды не удалось прочитать выделение. Выделите текст ещё раз и повторите попытку\n')

    @patch('sys.argv', ['edit_selection.py'])
    @patch('edit_selection.subprocess.check_output', return_value=b'synthetic')
    @patch('edit_selection.preview', side_effect=FileNotFoundError)
    def test_missing_preview_dependency(self, preview, read):
        with self.assertRaises(SystemExit) as error:
            edit.main()
        preview.assert_called_once_with('synthetic', 'synthetic')
        self.assertEqual(error.exception.code, 'Check the text selection and optional local model')

    @unittest.skipUnless(os.name == 'posix', 'Requires a shell script on PATH')
    def test_selection_errors(self):
        hint = 'Выделите текст и повторите попытку'
        cases = [
            ('', 0, hint),
            ('  \n', 0, hint),
        ]
        for code in (1, 7):
            cases.append((
                'synthetic selection', code,
                f'Не удалось прочитать выделение (wl-paste, код {code}). '
                'Выделите текст ещё раз и повторите попытку',
            ))
        with tempfile.TemporaryDirectory() as directory:
            paste = Path(directory) / 'wl-paste'
            paste.write_text(
                '#!/bin/sh\n'
                'echo "$@" > called\n'
                'printf "%s" "$SELECTION"\n'
                'exit "$STATUS"\n'
            )
            paste.chmod(0o700)
            script = (
                'import edit_selection as edit\n'
                'def unexpected_preview(*args): raise AssertionError("preview called")\n'
                'edit.preview = unexpected_preview\n'
                'edit.main()'
            )
            for selection, status, message in cases:
                with self.subTest(selection=selection, status=status):
                    marker = Path(directory) / 'called'
                    marker.unlink(missing_ok=True)
                    result = subprocess.run(
                        [sys.executable, '-c', script], cwd=directory,
                        env={'PATH': directory, 'PYTHONPATH': str(Path(edit.__file__).parent),
                             'SELECTION': selection, 'STATUS': str(status)},
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(marker.read_text(), '--primary --no-newline --type text\n')
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stderr, message + '\n')

    @patch('sys.argv', ['edit_selection.py'])
    @patch('edit_selection.subprocess.check_output')
    @patch('edit_selection.preview')
    @patch('edit_selection.generate')
    @patch('edit_selection.clean', wraps=edit.clean)
    def test_selection_byte_limit(self, clean, generate, preview, read):
        for text, size in (('a' * 32769, '32 769'),
                          ('я' * 16384 + 'a', '32 769'),
                          ('я' * 16385, '32 770')):
            with self.subTest(size=size, first=text[0]):
                read.return_value = text.encode()
                with self.assertRaises(SystemExit) as error:
                    edit.main()
                self.assertEqual(str(error.exception),
                                 f'Выделено {size} байт. Сократите текст до 32 768 байт и повторите попытку')
                clean.assert_not_called()
                generate.assert_not_called()
                preview.assert_not_called()

        for text in ('a' * 32768, 'я' * 16384):
            with self.subTest(character=text[0]):
                clean.reset_mock()
                preview.reset_mock()
                read.return_value = text.encode()
                edit.main()
                clean.assert_called_once_with(text)
                preview.assert_called_once_with(text, text)

    def test_cleanup(self):
        self.assertEqual(edit.clean('Привет привет , друг!\nДа да'), 'Привет, друг!\nДа')

    @patch('edit_selection.http.client.HTTPConnection')
    def test_local_only(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"response":"result"}'
        self.assertEqual(edit.generate('text', 'local:1', 'Edit'), 'result')
        connect.assert_called_once_with('127.0.0.1', 11434, timeout=60)
        response.status = 302
        with self.assertRaises(ValueError):
            edit.generate('text', 'local:1', 'Edit')
        with self.assertRaises(ValueError):
            edit.generate('text', 'cloud:1', 'Edit')

    @patch('edit_selection.preview')
    @patch('edit_selection.generate', return_value='Hello')
    @patch('edit_selection.subprocess.check_output', return_value='Привет'.encode())
    @patch('sys.argv', ['edit_selection.py', '--model', 'test', '--translate', 'English'])
    def test_translation_preview(self, read, generate, preview):
        edit.main()
        self.assertIn('English', generate.call_args.args[2])
        preview.assert_called_once_with('Привет', 'Hello')
