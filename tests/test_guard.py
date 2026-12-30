import json
import unittest
from unittest.mock import MagicMock, patch
import guard


class ClipboardReadyTest(unittest.TestCase):
    @patch.dict('os.environ', REMARK_FAST_PASTE='1')
    @patch('guard.time')
    def test_fast_paste_after_sleep(self, clock):
        for wake, ready in ((.150, True), (.159, False)):
            with self.subTest(wake=wake):
                clock.monotonic.return_value = 0
                def read():
                    if clock.monotonic.return_value == 0:
                        clock.monotonic.return_value = .149
                        return b'other'
                    return b'Phrase'

                def sleep(seconds):
                    self.assertEqual(seconds, .01)
                    clock.monotonic.return_value = wake

                clock.sleep.side_effect = sleep
                injector = MagicMock()
                injector._save_clipboard.side_effect = read
                result = guard.clipboard_ready(injector, 'Phrase')
                self.assertEqual((injector._save_clipboard.call_count, result),
                                 (2 if ready else 1, ready))

    @patch.dict('os.environ', REMARK_FAST_PASTE='1')
    @patch('guard.time')
    def test_fast_paste_encodes_once(self, clock):
        class CountingText(str):
            calls = 0

            def encode(self, *args, **kwargs):
                self.calls += 1
                return super().encode(*args, **kwargs)

        expected = 'Тест 🙂'.encode()
        for reads, ready in ((1, True), (10, True), (16, False)):
            with self.subTest(reads=reads):
                text = CountingText('Тест 🙂')
                injector = MagicMock()
                injector._save_clipboard.side_effect = [b'other'] * (reads - 1) + [
                    expected if ready else b'other'
                ]
                clock.reset_mock()
                clock.monotonic.side_effect = lambda: clock.sleep.call_count / 100
                self.assertIs(guard.clipboard_ready(injector, text), ready)
                self.assertEqual(injector._save_clipboard.call_count, reads)
                self.assertEqual(clock.sleep.call_count, reads - 1)
                for call in clock.sleep.call_args_list:
                    self.assertEqual(call.args, (.01,))
                self.assertEqual(text.calls, 1)


class FocusTest(unittest.TestCase):
    def test_cursor_only_when_context_can_change_text(self):
        target = {'address': '0x123', 'pid': 12, 'class': 'writer'}
        prefs = {'context_apps': ['writer']}
        for raw, expected, launches in (
            (' привет', ' привет', 0),
            ('\tпривет', '\tпривет', 0),
            ('привет', ' привет', 1),
        ):
            with self.subTest(raw=raw), patch('guard.settings', return_value=prefs), \
                    patch('guard.resolve', return_value='ctrl+v'), \
                    patch('guard.matches', return_value=True), \
                    patch('guard.subprocess.run') as run, patch('guard.remember') as remember, \
                    patch('guard.clipboard_ready', return_value=True):
                self.assertEqual(guard.format_text(raw, 'writer', prefs), raw)
                run.return_value.returncode = 0
                run.return_value.stdout = 'слово'.encode()
                injector = MagicMock()
                injector._save_clipboard.side_effect = [b'old', expected.encode()]
                self.assertTrue(guard._paste(injector, raw, target))
                remember.assert_called_once_with(expected)
                injector._copy_text_to_clipboard.assert_called_once_with(expected)
                injector._send_shortcut_hyprland.assert_called_once_with('ctrl+v', target['address'])
                for call in run.call_args_list:
                    self.assertTrue(call.args[0][2].endswith('/cursor.py'))
                self.assertEqual(run.call_count, launches)

    def test_paste_focus_checks(self):
        text = 'Тест 42'
        for app, allowed, checks, switched in (
            ('test-editor', ['writer'], 4, False),
            ('writer', ['writer'], 5, False),
            ('writer', 'writer-extra', 4, False),
            ('writer', 42, 4, False),
            ('test-editor', ['writer'], 4, True),
        ):
            target = {'address': '0x123', 'pid': 12, 'class': app}
            windows = [json.dumps(target)] * checks
            if switched:
                windows[-1] = json.dumps(dict(target, address='0x456'))
            injector = MagicMock()
            injector._save_clipboard.side_effect = [b'old', text.encode(), text.encode()]
            injector._copy_text_to_clipboard.return_value = True
            injector._send_shortcut_hyprland.return_value = True
            with self.subTest(app=app, allowed=allowed, switched=switched), \
                    patch.object(guard, 'settings', return_value={'context_apps': allowed}), \
                    patch.object(guard, 'resolve', return_value='ctrl+v'), \
                    patch.object(guard.subprocess, 'check_output', side_effect=windows + [windows[-1]]) as focus, \
                    patch.object(guard.subprocess, 'run') as cursor, \
                    patch.object(guard.time, 'sleep'), patch.object(guard, 'remember'), \
                    patch.object(guard, 'offer', return_value=False):
                cursor.return_value.returncode = 0
                cursor.return_value.stdout = b''
                result = guard._paste(injector, text, target)
                self.assertEqual(focus.call_count, checks)
                for call in focus.call_args_list:
                    self.assertEqual(call.args[0], ['/usr/bin/hyprctl', 'activewindow', '-j'])
                self.assertEqual(cursor.call_count, int(allowed == [app]))
                injector._copy_text_to_clipboard.assert_called_once_with(text)
                self.assertIs(result, not switched)
                if switched:
                    injector._send_shortcut_hyprland.assert_not_called()
                    injector._restore_clipboard.assert_called_once_with(b'old', injected=text.encode(), delay=0)
                else:
                    injector._send_shortcut_hyprland.assert_called_once_with('ctrl+v', target['address'])

    def test_kitty_context_requires_paste_chord(self):
        target = {'address': '0x123', 'pid': 12, 'class': 'kitty'}
        other = dict(target, address='0x456')
        for first in (other, target):
            injector = MagicMock()
            injector._resolve_paste_chord.return_value = ('ctrl+shift+v', None)
            injector._get_application_rule.return_value = (None, None)
            injector.config_manager = None
            injector._save_clipboard.side_effect = [b'old', ' тест'.encode(), ' тест'.encode()]
            injector._send_shortcut_hyprland.return_value = True
            with self.subTest(first=first), \
                    patch.object(guard, 'settings', return_value={'context_apps': ['kitty']}), \
                    patch.object(guard, 'focused', side_effect=[first] + [target] * 5), \
                    patch.object(guard, 'field_tail', return_value='слово') as tail, \
                    patch.object(guard, 'remember') as remember, patch.object(guard, 'offer') as offer, \
                    patch.object(guard.time, 'sleep'), \
                    patch.object(guard.subprocess, 'check_output', return_value=b'["ctrl+v"]'):
                guard.paste(injector, 'тест', target)
                if first == other:
                    remember.assert_called_once_with('тест')
                    offer.assert_called_once_with('тест')
                    tail.assert_not_called()
                    injector._copy_text_to_clipboard.assert_not_called()
                    injector._send_shortcut_hyprland.assert_not_called()
                else:
                    injector._copy_text_to_clipboard.assert_called_once_with(' тест')
                    injector._send_shortcut_hyprland.assert_called_once_with('ctrl+v', target['address'])
                    offer.assert_not_called()

    def test_kitty_paste_lookup(self):
        target = {'address': '0x123', 'pid': 12, 'class': 'kitty'}
        text = 'Тест 42'
        injector = MagicMock()
        injector._resolve_paste_chord.return_value = ('ctrl+shift+v', None)
        injector._get_application_rule.return_value = (None, None)
        injector.config_manager = None
        injector._save_clipboard.side_effect = [b'old', text.encode(), text.encode()]
        injector._copy_text_to_clipboard.return_value = True
        injector._send_shortcut_hyprland.return_value = True
        prefs = {'context_apps': ['kitty']}
        with patch.object(guard, 'settings', return_value=prefs), \
                patch.object(guard, 'focused', return_value=target) as focus, \
                patch.object(guard, 'field_tail', return_value='') as tail, \
                patch.object(guard, 'remember') as remember, patch.object(guard, 'offer') as offer, \
                patch.object(guard.subprocess, 'check_output', return_value=b'["ctrl+v"]') as kitty:
            self.assertIs(guard.paste(injector, '   ', target), False)
            self.assertEqual(kitty.call_count, 0)
            self.assertFalse(injector.mock_calls)

            injector._resolve_paste_chord.return_value = (False, None)
            self.assertIs(guard.paste(injector, text, target), False)
            focus.assert_not_called()
            tail.assert_not_called()
            remember.assert_not_called()
            offer.assert_not_called()
            self.assertEqual(injector.method_calls, [unittest.mock.call._resolve_paste_chord(target)])

            injector._resolve_paste_chord.return_value = ('ctrl+shift+v', None)
            self.assertIs(guard.paste(injector, text, target), True)
            kitty.assert_called_once()
            injector._send_shortcut_hyprland.assert_called_once_with('ctrl+v', target['address'])

    def test_context_only_for_nonblank_text(self):
        target = {'address': '0x123', 'pid': 12, 'class': 'test-editor'}
        prefs = {'commands': True, 'context_apps': ['test-editor']}
        for phrase in ('Ремарк, удали последнее предложение', '   ', 'привет'):
            injector = MagicMock()
            with self.subTest(phrase=phrase), patch.object(guard, 'settings', return_value=prefs), \
                    patch.object(guard, 'resolve', return_value='ctrl+v'), \
                    patch.object(guard.subprocess, 'check_output', return_value=b'{"address":"0x123","pid":12,"class":"test-editor"}') as window, \
                    patch.object(guard.subprocess, 'run') as cursor, \
                    patch.object(guard, 'remember') as remember, patch.object(guard, 'offer', return_value=False) as offer:
                cursor.return_value.returncode = 0
                cursor.return_value.stdout = 'Конец.'.encode()
                injector._save_clipboard.side_effect = OSError
                self.assertIs(guard.paste(injector, phrase, target), False)
                if phrase == 'привет':
                    remember.assert_called_once_with(' Привет')
                    self.assertTrue(window.called)
                    cursor.assert_called_once()
                    self.assertTrue(cursor.call_args.args[0][2].endswith('/cursor.py'))
                else:
                    remember.assert_not_called()
                    offer.assert_not_called()
                    self.assertFalse(injector.mock_calls)
                    self.assertEqual((window.call_count, cursor.call_count), (0, 0))

    def test_focus_during_final_read(self):
        target = {'address': '0x123', 'pid': 12, 'class': 'test-editor'}
        text = 'Тест 42'
        for fast in ('0', '1'):
            for switch in (True, False):
                injector = MagicMock()
                injector._send_shortcut_hyprland.return_value = True

                def read():
                    if switch and injector._save_clipboard.call_count == 3:
                        focus.return_value = dict(target, address='0x124')
                    return b'old' if injector._save_clipboard.call_count == 1 else text.encode()

                injector._save_clipboard.side_effect = read
                with self.subTest(fast=fast, switch=switch), patch.dict('os.environ', REMARK_FAST_PASTE=fast), \
                        patch.object(guard, 'settings', return_value={}), \
                        patch.object(guard, 'resolve', return_value='ctrl+v'), \
                        patch.object(guard, 'focused', return_value=target) as focus, \
                        patch.object(guard, 'remember') as remember, \
                        patch.object(guard, 'offer', return_value=False) as offer:
                    ok = guard.paste(injector, text, target)
                    remember.assert_called_once_with(text)
                    if switch:
                        injector._send_shortcut_hyprland.assert_not_called()
                        offer.assert_called_once_with(text)
                    else:
                        injector._send_shortcut_hyprland.assert_called_once_with('ctrl+v', target['address'])
                        offer.assert_not_called()
                    self.assertIs(ok, not switch)
                    injector._restore_clipboard.assert_called_once_with(
                        b'old', injected=text.encode(), delay=0 if switch else 5)

    @patch.object(guard, 'settings', return_value={})
    @patch.object(guard, 'remember')
    def test_paste(self, remember, settings):
        a = {'address': '0x123', 'pid': 12, 'class': 'test-editor'}
        b = dict(a, address='0x124')
        for seq in ([b], [None], [dict(a, pid=44)], [a,b], [a,a,b], [a,a,a,a]):
            with self.subTest(seq=seq), patch.object(guard, 'focused', side_effect=seq), \
                    patch.object(guard, 'offer', return_value=False) as offer:
                m = MagicMock()
                m._resolve_paste_chord.return_value = ('ctrl+v', None)
                m._save_clipboard.return_value = b'test'
                m._send_shortcut_hyprland.return_value = True
                ok = guard.paste(m, 'test', a)
                self.assertEqual(ok, seq == [a,a,a,a])
                self.assertEqual(offer.called, not ok)
                self.assertEqual(m._send_shortcut_hyprland.called, ok)
                self.assertEqual(m._copy_text_to_clipboard.called, len(seq) >= 3)

    @patch('guard.time.sleep')
    @patch('guard.settings', return_value={})
    def test_kitty_focus(self, settings, sleep):
        target = {'address': '0xa', 'pid': 12, 'class': 'kitty'}
        other = dict(target, address='0xb')
        for state, launches in [('before', 0), ('during', 1), ('stable', 1), ('disabled', 0)]:
            injector = MagicMock()
            injector.config_manager = None
            injector._resolve_paste_chord.return_value = (
                False if state == 'disabled' else 'ctrl+v', None)
            injector._get_application_rule.return_value = (None, {})
            injector._save_clipboard.side_effect = [b'old', b'test', b'test']
            injector._send_shortcut_hyprland.return_value = True
            with self.subTest(state=state), patch('guard.focused') as focus, \
                    patch('guard.remember') as remember, patch('guard.offer', return_value=False) as offer, \
                    patch('paste_keys.subprocess.check_output') as kitty:
                focus.return_value = other if state in ('before', 'disabled') else target

                def run_kitty(command, **kwargs):
                    self.assertEqual(command[:2], ['/usr/bin/kitty', '+runpy'])
                    if state == 'during':
                        focus.return_value = other
                    return b'["ctrl+shift+v"]'

                kitty.side_effect = run_kitty
                self.assertIs(guard.paste(injector, 'test', target), state == 'stable')
                self.assertEqual(kitty.call_count, launches)
                if state == 'disabled':
                    remember.assert_not_called()
                    focus.assert_not_called()
                else:
                    remember.assert_called_once_with('test')
                if state in ('before', 'during'):
                    offer.assert_called_once_with('test')
                else:
                    offer.assert_not_called()
                if state == 'stable':
                    injector._copy_text_to_clipboard.assert_called_once_with('test')
                    injector._send_shortcut_hyprland.assert_called_once_with('ctrl+shift+v', '0xa')
                else:
                    injector._save_clipboard.assert_not_called()
                    injector._copy_text_to_clipboard.assert_not_called()
                    injector._restore_clipboard.assert_not_called()
                    injector._send_shortcut_hyprland.assert_not_called()

    def test_manual_copy_failure_after_focus_change(self):
        target = {'address': '0xa', 'pid': 1, 'class': 'editor'}
        injector = MagicMock()

        failure = 'Не удалось скопировать текст'
        for code, action, second_error, expected in (
            (0, b'retry\n', False, 'Текст скопирован'),
            (0, b'retry', True, failure),
            (0, b'', False, None),
            (1, b'retry', False, None),
        ):
            copies = []
            notices = []

            def command(args, **kwargs):
                if args == ['wl-copy']:
                    copies.append(kwargs['input'])
                    if kwargs.get('check') and (len(copies) == 1 or second_error):
                        raise guard.subprocess.CalledProcessError(7, args)
                else:
                    notices.append(args)
                    if len(notices) == 2:
                        return guard.subprocess.CompletedProcess(args, code, stdout=action)
                return guard.subprocess.CompletedProcess(args, 0, stdout=b'copy')

            with self.subTest(code=code, action=action, second_error=second_error), patch('guard.settings', return_value={}), patch('guard.resolve', return_value='ctrl+v'), \
                    patch('guard.focused', return_value=dict(target, address='0xb')), \
                    patch('guard.remember') as remember, patch('guard.subprocess.run', side_effect=command), \
                    patch('guard.threading.Thread', side_effect=lambda target, daemon: MagicMock(start=target)):
                self.assertFalse(guard.paste(injector, 'draft-214', target))
                remember.assert_called_once_with('draft-214')
                self.assertEqual(injector.mock_calls, [])
                self.assertEqual(copies, [b'draft-214'] * (2 if expected else 1))
                self.assertIn('retry=Повторить', notices[1])
                self.assertEqual(notices[1][-1], failure)
                self.assertEqual(notices[2:], [['notify-send', '-a', 'Remark', expected]] if expected else [])

    def test_notification_status_after_focus_change(self):
        target = {'address': '0xa', 'pid': 1, 'class': 'editor'}
        for code, output in ((1, b'stdout-marker'), (0, b'')):
            injector = MagicMock()
            reply = guard.subprocess.CompletedProcess(['notify-send'], code, output, b'stderr-marker')
            with self.subTest(code=code), patch('guard.settings', return_value={}), \
                    patch('guard.resolve', return_value='ctrl+v'), \
                    patch('guard.focused', return_value=dict(target, address='0xb')), \
                    patch('guard.remember') as remember, patch('guard.subprocess.run', return_value=reply) as run, \
                    patch('guard.threading.Thread', side_effect=lambda target, daemon: MagicMock(start=target)), \
                    patch('builtins.print') as log:
                self.assertFalse(guard.paste(injector, 'draft-206', target))
                remember.assert_called_once_with('draft-206')
                self.assertEqual(injector.mock_calls, [])
                self.assertEqual([c.args[0][0] for c in run.call_args_list], ['notify-send'])
                if code:
                    log.assert_called_once_with('[Remark] notify-send exited with code 1', flush=True)
                else:
                    log.assert_not_called()

    def test_manual_copy(self):
        for code, action, expected in ((0, b'copy\n', 1), (0, b'', 0), (1, b'copy\n', 0)):
            with self.subTest(code=code, action=action), patch.object(guard.threading, 'Thread',
                    side_effect=lambda target, daemon: MagicMock(start=target)), \
                    patch.object(guard.subprocess, 'run') as run:
                run.return_value.returncode = code
                run.return_value.stdout = action
                guard.offer('test phrase')
                copies = [c for c in run.call_args_list if c.args[0][0] == 'wl-copy']
                self.assertEqual(len(copies), expected)
                self.assertEqual(run.call_count, 1 + 2 * expected)
                self.assertNotIn('test phrase', str(run.call_args_list[0]))
                if expected:
                    self.assertEqual(copies[0].kwargs['input'], b'test phrase')

    @patch.dict('os.environ', REMARK_FAST_PASTE='1')
    def test_readback(self):
        m = MagicMock()
        m._save_clipboard.side_effect = [None, b'hello']
        self.assertTrue(guard.clipboard_ready(m, 'hello'))
        m._save_clipboard.side_effect = None
        m._save_clipboard.return_value = b'something else'
        self.assertFalse(guard.clipboard_ready(m, 'hello'))
