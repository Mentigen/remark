import os
import unittest
from portable import export_profile, import_profile


class Profile(unittest.TestCase):
    def test_export_case_duplicates(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from vocabulary import load, write

        with TemporaryDirectory() as root:
            path = Path(root) / 'profile.json'
            with self.assertRaisesRegex(ValueError, 'Conflict'):
                write(path, export_profile({'vocabulary': {'API': 'А', 'api': 'Б'}}))
            self.assertFalse(path.exists())

            write(path, export_profile({'vocabulary': {'API': 'А', 'api': 'А'}}))
            profile = load(path)
            self.assertEqual(profile['vocabulary'], {'API': 'А'})
            self.assertEqual(import_profile({}, profile)['vocabulary'], {'API': 'А'})

    def test_roundtrip(self):
        data = {'commands': True, 'vocabulary': {'код':'Code'}}
        profile = export_profile(dict(data, history=['secret'], model='secret', replay=True, token='secret'))
        self.assertNotIn('secret', str(profile))
        self.assertEqual(import_profile({'replay': False}, profile), dict(data, replay=False))

    def test_reject(self):
        original = {'vocabulary': {'Код': 'A'}}
        for extra in ({'options': {'replay':True}}, {'version':True}, {'unknown':0},
                      {'vocabulary': {'код':'B'}}, {'options':{'commands':1}}):
            with self.assertRaises(ValueError):
                import_profile(original, dict(export_profile({}), **extra))

    @unittest.skipUnless(os.getenv('REMARK_SANDBOX_TEST') == '1', 'offscreen only')
    def test_profile_import_dialog(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, "-m", "unittest", "test_profile.Profile.run_dialog"],
                       env=dict(os.environ, PYTHONPATH="tests"), check=True)

    @unittest.skipUnless(os.getenv('REMARK_SANDBOX_TEST') == '1', 'offscreen only')
    def test_preferences_dialog(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, '-m', 'unittest', 'test_profile.Profile.run_matrix'],
                       env=dict(os.environ, PYTHONPATH='tests'), check=True)

    def run_matrix(self):
        import sys
        import traceback
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from PyQt6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QPushButton
        import standalone
        import vocabulary
        from preferences import OPTIONS

        def check(app, win, timer):
            for importing in (True, False):
                for existed, conflict in ((False, False), (True, False), (False, True), (True, True)):
                    with self.subTest(importing=importing, existed=existed, conflict=conflict), TemporaryDirectory() as root:
                        path = Path(root) / 'remark-linux/preferences.json'
                        path.parent.mkdir()
                        if existed:
                            path.write_bytes(b'{}')
                        backup = path.with_suffix('.json.bak')
                        backup.write_bytes(b'{"commands":false}')
                        profile = Path(root) / 'profile.json'
                        vocabulary.write(profile, export_profile({'vocabulary': {'API': 'А'}}))

                        def interact(dialog):
                            if conflict:
                                if existed:
                                    path.unlink()
                                else:
                                    path.write_bytes(b'{}')
                            if importing:
                                next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Импорт профиля').click()
                            else:
                                next(b for b in dialog.findChildren(QCheckBox) if b.text() == OPTIONS['commands']).click()
                                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
                            app.processEvents()
                            return dialog.result()

                        errors = []
                        win.status.clear()
                        with (
                            patch.dict(os.environ, XDG_CONFIG_HOME=root),
                            patch.object(sys, 'excepthook', lambda *args: errors.extend(traceback.format_exception(*args))),
                            patch.object(QDialog, 'exec', interact),
                            patch.object(QFileDialog, 'getOpenFileName', return_value=(str(profile), '')),
                            patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes),
                            patch.object(QMessageBox, 'warning') as warning,
                        ):
                            try:
                                win.configure()
                                app.processEvents()
                            except Exception:
                                errors.append(traceback.format_exc())
                        raw = path.read_bytes() if path.exists() else None
                        self.assertFalse(errors, (errors, raw, backup.read_bytes()))
                        self.assertEqual(win.status.text(), '')
                        if conflict:
                            warning.assert_called_once_with(
                                unittest.mock.ANY, 'Импорт' if importing else 'Настройки',
                                'Настройки изменены в другом окне. Открой настройки заново')
                            self.assertEqual(raw, None if existed else b'{}')
                        else:
                            warning.assert_not_called()
                            data = vocabulary.load(path)
                            if importing:
                                self.assertEqual(data['vocabulary'], {'API': 'А'})
                            else:
                                self.assertIs(data['commands'], True)
                        self.assertEqual(backup.read_bytes(), b'{}' if existed and not conflict else b'{"commands":false}')
            timer.singleShot(0, app.quit)

        standalone.desktop(check)

    def run_dialog(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import sys
        from unittest.mock import patch
        from PyQt6.QtWidgets import QCheckBox, QDialog, QFileDialog, QMessageBox, QPushButton
        import standalone
        import vocabulary

        def check(app, win, timer):
            def click_import(dialog):
                button = next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Импорт профиля')
                button.click()
                return 0

            with TemporaryDirectory() as root, patch.dict('os.environ', XDG_CONFIG_HOME=root):
                settings = Path(root) / 'remark-linux/preferences.json'
                settings.parent.mkdir()
                def click_export(dialog):
                    dialogs.append(dialog.windowTitle())
                    button = next(b for b in dialog.findChildren(QPushButton) if b.text() == 'Экспорт настроек текста и словаря')
                    button.click()
                    return 0

                conflict = 'Не удалось прочитать настройки. У одного ключа разные значения. Проверьте preferences.json'
                for raw, message in (
                    (b'{"commands":true,"commands":false}', conflict),
                    (b'{"commands":false,"commands":true}', conflict),
                    (b'{"commands":true,"commands":true}', None),
                    (b'{', 'Не удалось прочитать настройки. Проверьте preferences.json'),
                ):
                    with self.subTest(raw=raw), TemporaryDirectory() as folder:
                        target = Path(folder) / 'export.json'
                        settings.write_bytes(raw)
                        bak = settings.with_suffix('.json.bak')
                        bak.write_bytes(b'{"commands":false}')
                        with (
                            patch.object(QDialog, 'exec', click_export),
                            patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target), '')) as choose,
                            patch.object(QMessageBox, 'warning') as warning,
                        ):
                            dialogs = []
                            win.configure()
                        self.assertEqual(settings.read_bytes(), raw)
                        self.assertEqual(bak.read_bytes(), b'{"commands":false}')
                        if message:
                            self.assertEqual(dialogs, [])
                            choose.assert_not_called()
                            self.assertFalse(target.exists())
                            warning.assert_called_once_with(win, 'Настройки', message)
                        else:
                            warning.assert_not_called()
                            self.assertEqual(dialogs, ['Настройки текста'])
                            self.assertIs(vocabulary.load(target)['options']['commands'], True)

                original = b'{"commands":false,"vocabulary":{}}'
                profile = Path(root) / 'profile.json'
                for second in ('два', 'один'):
                    settings.write_bytes(original)
                    with (
                        self.subTest(second=second),
                        patch.object(QDialog, 'exec', click_import),
                        patch.object(QFileDialog, 'getOpenFileName', return_value=(str(profile), '')),
                        patch.object(QMessageBox, 'warning') as warning,
                        patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as question,
                        patch.object(vocabulary, 'save', wraps=vocabulary.save) as save,
                    ):
                        profile.write_text('{"version":1,"options":{"commands":true},'
                                           '"vocabulary":{"тест":"один","тест":"' + second + '"}}')
                        win.configure()
                        if second == 'два':
                            warning.assert_called_once()
                            question.assert_not_called()
                            save.assert_not_called()
                            self.assertEqual(settings.read_bytes(), original)
                        else:
                            warning.assert_not_called()
                            question.assert_called_once()
                            save.assert_called_once()
                            self.assertEqual(vocabulary.load(settings), {'commands': True, 'vocabulary': {'тест': 'один'}})

                backup = settings.with_suffix('.json.bak')
                for versions in ('1.0,1', '1,1.0', '1', '1,1'):
                    settings.write_bytes(original)
                    backup.write_bytes(b'{}')
                    fields = ','.join('"version":' + v for v in versions.split(','))
                    profile.write_text('{' + fields + ',"options":{},"vocabulary":{"тест":"Test"}}',
                                       encoding='utf-8')
                    with (
                        self.subTest(versions=versions),
                        patch.object(QDialog, 'exec', click_import),
                        patch.object(QFileDialog, 'getOpenFileName', return_value=(str(profile), '')),
                        patch.object(QMessageBox, 'warning') as warning,
                        patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as question,
                    ):
                        win.configure()
                        if '1.0' in versions:
                            question.assert_not_called()
                            warning.assert_called_once()
                            self.assertEqual(settings.read_bytes(), original)
                            self.assertEqual(backup.read_bytes(), b'{}')
                        else:
                            warning.assert_not_called()
                            question.assert_called_once()
                            self.assertEqual(vocabulary.load(settings)['vocabulary'], {'тест': 'Test'})

                choices = QMessageBox.StandardButton
                for case in ('deep', 'cancel', 'apply', 'conflict', 'untouched', 'matching', 'defaults'):
                    settings.write_bytes(b'{}' if case == 'defaults' else original)
                    backup.write_bytes(b'{}')
                    options = {'commands': True} if case in ('untouched', 'matching') else {}
                    profile.unlink()
                    vocabulary.write(profile, dict(export_profile({'vocabulary': {'код': 'Code'}}), options=options))

                    def edit(dialog):
                        technical, commands, corrections = dialog.findChildren(QCheckBox)
                        self.assertTrue(technical.isChecked())
                        self.assertFalse(commands.isChecked())
                        self.assertFalse(corrections.isChecked())
                        if case == 'defaults':
                            technical.click()
                            corrections.click()
                        elif case != 'untouched':
                            commands.click()
                        if case == 'deep':
                            valid = profile.read_bytes()
                            profile.write_text('{"version":1,"options":{},"vocabulary":'
                                               + '[' * 10000 + '0' + ']' * 10000 + '}')
                            with patch.object(sys, 'excepthook') as hook:
                                click_import(dialog)
                                if hook.called:
                                    raise hook.call_args.args[1]
                            warning.assert_called_once()
                            self.assertIn('формат', warning.call_args.args[2])
                            question.assert_not_called()
                            closed.assert_not_called()
                            self.assertTrue(commands.isChecked())
                            self.assertEqual(settings.read_bytes(), original)
                            self.assertEqual(backup.read_bytes(), b'{}')
                            profile.write_bytes(valid)
                        if case == 'conflict':
                            settings.write_bytes(b'{"commands":true}')
                        click_import(dialog)
                        if case in ('cancel', 'conflict'):
                            self.assertTrue(commands.isChecked())
                            closed.assert_not_called()
                        return 0

                    answer = choices.No if case == 'cancel' else choices.Yes
                    with (
                        self.subTest(case=case),
                        patch.object(QDialog, 'exec', edit),
                        patch.object(QDialog, 'reject') as closed,
                        patch.object(QFileDialog, 'getOpenFileName', return_value=(str(profile), '')),
                        patch.object(QMessageBox, 'warning') as warning,
                        patch.object(QMessageBox, 'question', return_value=answer) as question,
                    ):
                        win.configure()
                        question.assert_called_once()
                        _, _, message, _, default = question.call_args.args
                        self.assertEqual(default, choices.No)
                        self.assertEqual('Голосовые команды' in message, case not in ('untouched', 'matching', 'defaults'))
                        for label in ('Технические термины', 'Исправлять оговорки'):
                            self.assertEqual(label in message, case == 'defaults')
                        if case == 'conflict':
                            warning.assert_called_once()
                            self.assertIn('изменены', warning.call_args.args[2])
                            self.assertEqual(settings.read_bytes(), b'{"commands":true}')
                        elif case == 'deep':
                            warning.assert_called_once()
                        else:
                            warning.assert_not_called()
                        if case == 'cancel':
                            self.assertEqual(settings.read_bytes(), original)
                        if case in ('cancel', 'conflict'):
                            self.assertEqual(backup.read_bytes(), b'{}')
                        else:
                            closed.assert_called_once()
                            result = vocabulary.load(settings)
                            self.assertEqual(result['vocabulary'], {'код': 'Code'})
                            if case != 'defaults':
                                self.assertIs(result['commands'], bool(options))

            win.close()
            timer.singleShot(0, app.quit)

        with patch.object(standalone, 'MAC', False), patch.object(standalone, 'sources', return_value=[]):
            standalone.desktop(check)

    def test_profile_size_limit(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import vocabulary

        words = {f'{i:06}' + 'я' * 128: 'ю' * 128 for i in range(2000)}
        settings = dict(technical=False, commands=True, corrections=True, vocabulary=words)
        profile = export_profile(settings)
        limit = 1 << 20
        compact = json.dumps(profile, ensure_ascii=False, separators=(',', ':')).encode()
        # Add one ASCII byte per term until the profile exactly fills the limit.
        for key in list(words)[:limit - len(compact)]:
            words[key] += 'a'
        profile = export_profile(settings)

        with TemporaryDirectory() as root:
            target = Path(root) / 'profile.json'
            vocabulary.write(target, profile)
            original = target.read_bytes()
            self.assertEqual(len(original), limit)
            self.assertEqual(import_profile({}, vocabulary.load(target)), settings)
            with self.assertRaises(FileExistsError):
                vocabulary.write(target, {})
            self.assertEqual(target.read_bytes(), original)

            words[next(iter(words))] += 'b'
            extra = Path(root) / 'extra.json'
            with self.assertRaisesRegex(ValueError, '1 MiB'):
                vocabulary.write(extra, export_profile(settings))
            self.assertFalse(extra.exists())

            pairs = list(words.items())
            current = {'vocabulary': dict(pairs[:1000]), 'model': 'x' * 100}
            incoming = dict(profile, vocabulary=dict(pairs[1000:]))
            path = Path(root) / 'preferences.json'
            backup = path.with_suffix('.json.bak')
            vocabulary.write(path, current)
            vocabulary.write(backup, {})
            before = path.read_bytes(), backup.read_bytes()
            merged = import_profile(current, incoming)
            with patch.object(Path, 'open', autospec=True, side_effect=Path.open) as opened:
                with self.assertRaisesRegex(ValueError, '1 MiB'):
                    vocabulary.save(path, merged, current, existed=True)
                opened.assert_not_called()
            self.assertEqual((path.read_bytes(), backup.read_bytes()), before)
