"""Preview an edit to a Wayland primary selection. Never synthesize keystrokes."""
import argparse
import http.client
import json
import re
import subprocess
import sys


MAX_SELECTION_BYTES = 32768


def clean(text):
    text = re.sub(r'(?iu)\b(\w+)(?:[ \t]+\1\b)+', r'\1', text)
    return re.sub(r'[ \t]+([.,!?])', r'\1', text)


def generate(text, model, instruction):
    if not re.fullmatch(r'[\w.:/-]+', model) or 'cloud' in model.lower():
        raise ValueError('Choose an installed offline model')
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=60)
    try:
        body = json.dumps({'model': model, 'stream': False, 'prompt': text,
                           'system': instruction + ' Return edited text only.'})
        conn.request('POST', '/api/generate', body, {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('Local model unavailable')
        data = json.loads(response.read(1048576))
        value = data.get('response') if isinstance(data, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Empty response')
        return value
    finally:
        conn.close()


def preview(text, result):
    from PyQt6.QtWidgets import QApplication, QDialog, QVBoxLayout, QPlainTextEdit, QDialogButtonBox, QLabel
    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    dialog.setWindowTitle('Remark: сравнить и скопировать')
    layout = QVBoxLayout(dialog)
    source = QPlainTextEdit(text)
    source.setReadOnly(True)
    layout.addWidget(source)
    draft = QPlainTextEdit(result)
    draft.setTabChangesFocus(True)
    layout.addWidget(draft)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    buttons.addButton('Скопировать', QDialogButtonBox.ButtonRole.AcceptRole)
    error = QLabel()
    error.hide()
    draft.textChanged.connect(error.hide)
    layout.addWidget(error)

    def copy_draft():
        try:
            subprocess.run(['wl-copy'], input=draft.toPlainText().encode(), check=True, timeout=4)
        except FileNotFoundError:
            error.setText('Команда wl-copy не найдена. Проверьте установку wl-clipboard и PATH')
        except PermissionError:
            error.setText('Нет прав на запуск wl-copy. Проверьте права на выполнение команды')
        except subprocess.TimeoutExpired:
            error.setText("За 4 секунды не удалось подтвердить копирование. Повторите попытку")
        except subprocess.CalledProcessError as exc:
            error.setText(f'Не удалось скопировать текст (wl-copy, код {exc.returncode}). Повторите попытку')
        except (OSError, subprocess.SubprocessError):
            error.setText('Не удалось скопировать текст. Повторите попытку')
        else:
            dialog.accept()
            return
        error.show()
        draft.setFocus()

    buttons.accepted.connect(copy_draft)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(640, 480)
    dialog.exec()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model')
    parser.add_argument('--translate', metavar='LANGUAGE')
    parser.add_argument('--instruction', default='Remove filler words and repetitions, preserve meaning and language.')
    args = parser.parse_args()
    if args.translate:
        if not args.model:
            parser.error('--translate requires an installed offline --model')
        args.instruction = 'Translate the selection into ' + args.translate
    try:
        try:
            raw = subprocess.check_output(['wl-paste', '--primary', '--no-newline', '--type', 'text'], timeout=3)
        except subprocess.CalledProcessError as error:
            sys.exit(f'Не удалось прочитать выделение (wl-paste, код {error.returncode}). '
                     'Выделите текст ещё раз и повторите попытку')
        except subprocess.TimeoutExpired:
            sys.exit('За 3 секунды не удалось прочитать выделение. Выделите текст ещё раз и повторите попытку')
        except FileNotFoundError:
            sys.exit('Команда wl-paste не найдена. Проверьте установку wl-clipboard и PATH')
        except PermissionError:
            sys.exit('Нет прав на запуск wl-paste. Проверьте права на выполнение команды')
        if len(raw) > MAX_SELECTION_BYTES:
            size = f'{len(raw):_}'.replace('_', '\u202f')
            limit = f'{MAX_SELECTION_BYTES:_}'.replace('_', '\u202f')
            sys.exit(f'Выделено {size} байт. Сократите текст до {limit} байт и повторите попытку')
        if not raw.strip():
            sys.exit('Выделите текст и повторите попытку')
        try:
            text = raw.decode()
        except UnicodeDecodeError:
            sys.exit('Не удалось прочитать выделение в кодировке UTF-8. '
                     'Скопируйте текст в редактор с поддержкой UTF-8 и выделите его заново')
        result = generate(text, args.model, args.instruction) if args.model else clean(text)
        preview(text, result)
    except (ValueError, OSError, subprocess.SubprocessError, http.client.HTTPException):
        sys.exit('Check the text selection and optional local model')


if __name__ == '__main__':
    main()
