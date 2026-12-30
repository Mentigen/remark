import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import call, patch

import unittest

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit

from edit_selection import preview


class PreviewNavigation(unittest.TestCase):
    def test_copy_permission_denied_then_retry(self):
        app = QApplication.instance() or QApplication([])
        errors = []

        def exercise():
            dialog = app.activeModalWidget()
            try:
                draft = next(field for field in dialog.findChildren(QPlainTextEdit)
                             if not field.isReadOnly())
                message = dialog.findChild(QLabel)

                def copy():
                    QTest.keyClick(draft, Qt.Key.Key_Tab)
                    if dialog.focusWidget().text() != "Скопировать":
                        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
                    self.assertEqual(dialog.focusWidget().text(), "Скопировать")
                    QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Space)

                draft.setFocus()
                copy()
                self.assertTrue(message.isVisible())
                self.assertEqual(message.text(), "Нет прав на запуск wl-copy. Проверьте права на выполнение команды")
                self.assertIs(dialog.focusWidget(), draft)
                self.assertEqual(draft.toPlainText(), "черновик")
                QTest.keyClick(draft, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClicks(draft, "!")
                self.assertFalse(message.isVisible())
                copy()
                self.assertFalse(dialog.isVisible())
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            except Exception as error:
                errors.append(error)
                dialog.reject()

        denied = PermissionError(13, "Permission denied", "wl-copy")
        with patch("edit_selection.subprocess.run", side_effect=[denied, None]) as run:
            QTimer.singleShot(0, exercise)
            preview("исходник", "черновик")
        if errors:
            raise errors[0]
        self.assertEqual(run.call_args_list, [
            call(["wl-copy"], input=text.encode("utf-8"), check=True, timeout=4)
            for text in ("черновик", "черновик!")
        ])

    @unittest.skipIf(sys.platform == 'win32', 'POSIX shell stub')
    def test_copy_error_tracks_draft_edits(self):
        app = QApplication.instance() or QApplication([])
        errors = []
        with tempfile.TemporaryDirectory() as directory:
            calls = Path(directory) / "calls"
            command = Path(directory) / "wl-copy"
            command.write_text('#!/bin/sh\n/bin/cat >> "$CALLS"\nexit 7\n')
            command.chmod(0o700)

            def exercise():
                dialog = app.activeModalWidget()
                try:
                    draft = next(field for field in dialog.findChildren(QPlainTextEdit)
                                 if not field.isReadOnly())
                    message = dialog.findChild(QLabel)
                    draft.setFocus()
                    for expected in ("черновик", "черновикчерновик!"):
                        QTest.keyClick(draft, Qt.Key.Key_Tab)
                        if dialog.focusWidget().text() != "Скопировать":
                            QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
                        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)
                        self.assertIs(dialog.focusWidget(), draft)
                        self.assertTrue(message.isVisible())
                        self.assertIn("код 7", message.text())
                        self.assertEqual(calls.read_bytes(), expected.encode())
                        if expected == "черновик":
                            QTest.keyClick(draft, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
                            self.assertTrue(message.isVisible())
                            QTest.keyClicks(draft, "!")
                            self.assertFalse(message.isVisible())
                            self.assertEqual(calls.read_bytes(), expected.encode())
                except Exception as error:
                    errors.append(error)
                finally:
                    dialog.reject()

            with patch.dict(os.environ, PATH=directory, CALLS=str(calls)):
                QTimer.singleShot(0, exercise)
                preview("исходник", "черновик")
            if errors:
                raise errors[0]

    def test_tab_preserves_draft_and_reaches_both_buttons(self):
        app = QApplication.instance() or QApplication([])
        states = []
        original = "черновик"

        def navigate():
            dialog = app.activeModalWidget()
            try:
                draft = next(field for field in dialog.findChildren(QPlainTextEdit)
                             if not field.isReadOnly())
                buttons = dialog.findChild(QDialogButtonBox).buttons()
                draft.setFocus()
                for modifier in (Qt.KeyboardModifier.NoModifier,
                                 Qt.KeyboardModifier.ShiftModifier,
                                 Qt.KeyboardModifier.NoModifier,
                                 Qt.KeyboardModifier.NoModifier):
                    QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab, modifier)
                    focus = dialog.focusWidget()
                    target = "draft" if focus == draft else "other"
                    if focus in buttons:
                        target = buttons.index(focus)
                    states.append((target, draft.toPlainText()))
            finally:
                QTest.keyClick(dialog, Qt.Key.Key_Escape)

        QTimer.singleShot(0, navigate)
        preview("пример", original)
        self.assertEqual([value for _, value in states], [original] * 4, states)
        first, back, again, second = [target for target, _ in states]
        self.assertEqual(back, "draft")
        self.assertEqual(first, again)
        self.assertEqual({first, second}, {0, 1})

    @unittest.skipIf(sys.platform == 'win32', 'POSIX shell stub')
    def test_retry_after_copy_failure(self):
        self.check_copy_failure(Qt.Key.Key_Return)

    @unittest.skipIf(sys.platform == 'win32', 'POSIX shell stub')
    def test_escape_after_copy_failure(self):
        self.check_copy_failure(Qt.Key.Key_Escape)

    @unittest.skipIf(sys.platform == 'win32', 'POSIX command lookup')
    def test_missing_wl_copy(self):
        self.check_copy_failure(Qt.Key.Key_Escape, missing=True)

    @unittest.skipIf(sys.platform == 'win32', 'POSIX shell stub')
    def test_retry_after_copy_timeout(self):
        self.check_copy_failure(Qt.Key.Key_Return, timeout=True)

    def check_copy_failure(self, action, *, missing=False, timeout=False):
        app = QApplication.instance() or QApplication([])
        errors = []

        def exercise():
            dialog = app.activeModalWidget()
            try:
                draft = next(field for field in dialog.findChildren(QPlainTextEdit)
                             if not field.isReadOnly())
                draft.setFocus()
                draft.selectAll()
                draft.insertPlainText("Гамма")

                def select_copy():
                    QTest.keyClick(draft, Qt.Key.Key_Tab)
                    if dialog.focusWidget().text() != "Скопировать":
                        QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Tab)
                    self.assertEqual(dialog.focusWidget().text(), "Скопировать")

                select_copy()
                QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)
                self.assertTrue(dialog.isVisible())
                self.assertIs(dialog.focusWidget(), draft)
                self.assertEqual(draft.toPlainText(), "Гамма")
                message = dialog.findChild(QLabel)
                self.assertTrue(message.isVisible())
                if missing:
                    self.assertEqual(message.text(), "Команда wl-copy не найдена. Проверьте установку wl-clipboard и PATH")
                elif timeout:
                    self.assertEqual(message.text(), "За 4 секунды не удалось подтвердить копирование. Повторите попытку")
                else:
                    self.assertEqual(message.text(), "Не удалось скопировать текст (wl-copy, код 7). Повторите попытку")
                    self.assertEqual(calls.read_bytes(), b"x")
                if action == Qt.Key.Key_Return:
                    select_copy()
                QTest.keyClick(dialog.focusWidget(), action)
                self.assertFalse(dialog.isVisible())
            except Exception as error:
                errors.append(error)
            finally:
                dialog.reject()

        with tempfile.TemporaryDirectory() as directory:
            calls = Path(directory) / "calls"
            output = Path(directory) / "output"
            command = Path(directory) / "wl-copy"
            first_action = "exec /bin/sleep 5" if timeout else "exit 7"
            command.write_text(f"""#!/bin/sh
cd "$COPY_DIR" || exit 2
if [ ! -f calls ]; then
    printf x > calls
    {first_action}
fi
printf x >> calls
/bin/cat > output
""")
            command.chmod(0o700)
            if missing:
                command.unlink()
            with patch.dict(os.environ, PATH=directory, COPY_DIR=directory):
                QTimer.singleShot(0, exercise)
                preview("пример", "черновик")
            if errors:
                raise errors[0]
            if missing:
                self.assertFalse(calls.exists())
            elif action == Qt.Key.Key_Return:
                self.assertEqual(calls.read_bytes(), b"xx")
                self.assertEqual(output.read_bytes(), "Гамма".encode())
            else:
                self.assertEqual(calls.read_bytes(), b"x")
                self.assertFalse(output.exists())
