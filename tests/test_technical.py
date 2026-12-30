import unittest
from unittest.mock import MagicMock, patch

import guard
import technical
from formatting import format_text


class TechnicalVocabulary(unittest.TestCase):
    def render(self, text, **options):
        return format_text(text, 'writer', {'technical': True, **options})

    def test_dictionary(self):
        # Also catches collisions between generated abbreviations and explicit aliases.
        for alias, name in set(technical.entries()):
            with self.subTest(alias=alias):
                self.assertEqual(self.render(alias), name)

    def test_phrases_and_boundaries(self):
        self.assertEqual(self.render('Открой ГИТ хаб экшнс и докер компоуз.'),
                         'Открой GitHub Actions и Docker Compose.')
        self.assertEqual(self.render('На макбуке через эс эс эйч, эс-эс-эйч и эйпиай.'),
                         'На MacBook через SSH, SSH и API.')
        self.assertEqual(self.render('гит\nхаб, гитхаб_тест, гитхабчик'),
                         'гит\nхаб, гитхаб_тест, гитхабчик')
        self.assertEqual(self.render('гитхаб ремарк новый абзац докер', commands=True),
                         'GitHub\n\nDocker')

    def test_no_phonetic_guesses(self):
        self.assertEqual(self.render('Я постоянно использую постман.'), 'Я постоянно использую Postman.')
        self.assertEqual(self.render('Куда класть конфиг каэлестия?'), 'Куда класть конфиг Caelestia?')
        for text in ('Постоянная проверка.', 'Просто мне так удобнее.', 'Куда это класть?'):
            self.assertEqual(self.render(text), text)

    def test_no_technical_changes(self):
        for text in ('«открой гитхаб»', 'https://example.org/гитхаб', 'git status # гитхаб',
                     'ssh user@example.org', '`гитхаб`', 'Дословно: гитхаб', 'путь /tmp/гитхаб'):
            self.assertEqual(self.render(text), text)
        self.assertEqual(self.render('гитхаб', apps={'writer': 'literal'}), 'гитхаб')
        self.assertEqual(self.render('гитхаб', technical=False), 'гитхаб')
        self.assertEqual(format_text('гитхаб', '', {}), 'гитхаб')

    def test_personal_vocabulary_is_final(self):
        self.assertEqual(self.render('гит хаб и докер', vocabulary={'гит хаб': 'пайтон'}),
                         'пайтон и Docker')
        self.assertEqual(self.render('пул реквест', vocabulary={'пул реквест': 'PR'}), 'PR')

    def test_sentence_context(self):
        for text in ('В салат добавили редис.', 'Эрих Мария Ремарк', 'Уголовный кодекс РФ',
                     'В зоопарке живёт питон.', 'Зум камеры', 'Докер работал портовым грузчиком.'):
            self.assertEqual(self.render(text), text)
        self.assertEqual(self.render('Напиши скрипт на питоне. В зоопарке питон.'),
                         'Напиши скрипт на Python. В зоопарке питон.')
        self.assertEqual(self.render('Обнови кэш в редисе.'), 'Обнови кэш в Redis.')

    @patch('technical.time.monotonic')
    def test_follow_up(self, clock):
        topics = technical.RecentTerms()
        clock.return_value = 10
        topics.note(1, 'Python и другие слова')
        self.assertEqual(topics.active(1), {'Python'})
        def follow(text):
            return format_text(text, 'writer', {'technical': True}, recent=topics.active(1))
        self.assertEqual(follow('Обнови питон'), 'Обнови Python')
        self.assertEqual(follow('Проверь питона в зоопарке'), 'Проверь питона в зоопарке')
        clock.return_value += 241
        self.assertEqual(follow('Обнови питон'), 'Обнови питон')
        topics.note(1, 'Redis')
        self.assertFalse(topics.active(2))
        self.assertFalse(topics.active(1))

    @patch.object(guard, 'offer', return_value=False)
    @patch.object(guard, 'settings', return_value={'technical': True})
    @patch.object(guard, '_topics', new_callable=technical.RecentTerms)
    def test_paste_outcome(self, topics, settings, offer):
        target = {'address': '0x123', 'pid': 12, 'class': 'test-editor'}
        injector = MagicMock()
        injector._resolve_paste_chord.return_value = ('ctrl+v', None)
        injector._save_clipboard.side_effect = [b'old', b'Python', b'Python'] * 2
        with patch.object(guard, 'focused', return_value=target):
            for ok in (False, True):
                injector._send_shortcut_hyprland.return_value = ok
                self.assertEqual(guard.paste(injector, 'пайтон', target), ok)
                self.assertEqual(bool(topics.active((12, '0x123'))), ok)
