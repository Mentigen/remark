import unittest
from formatting import format_text


class Format(unittest.TestCase):
    def test_prose_initial_ios(self):
        options = {'apps': {'editor': 'prose'}}
        for raw, expected in (
            ('iOS поддерживает Swift', 'iOS поддерживает Swift.'),
            ('  iOS работает?', '  iOS работает?'),
            ('ios работает', 'Ios работает.'),
            ('iOS17 работает', 'IOS17 работает.'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, 'editor', options), expected)

    def test_prose_punctuation_after_language_names(self):
        options = {'apps': {'editor': 'prose'}}
        for raw, expected in (
            ('когда выйдет C++', 'Когда выйдет C++?'),
            ('где изучать «C#»', 'Где изучать «C#»?'),
            ('выбрали C#', 'Выбрали C#.'),
            ('когда выйдет C++?', 'Когда выйдет C++?'),
            ('значение A+', 'Значение A+'),
            ('выбрали ABC#', 'Выбрали ABC#'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, 'editor', options), expected)

    def test_comma_before_no_after_language_names(self):
        prose = {'apps': {'writer': 'prose'}}
        for name in ('\u0043++', '\u0043#'):
            with self.subTest(name=name):
                raw = f'изучал {name} но выбрал Python'
                expected = f'Изучал {name}, но выбрал Python.'
                self.assertEqual(format_text(raw, 'writer', prose), expected)
                self.assertEqual(format_text(raw.replace(' но', ', но'), 'writer', prose), expected)
                self.assertEqual(format_text(expected, 'writer', prose), expected)
                for mode in ('chat', 'literal'):
                    self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), raw)
        for name in ('A+', 'C+++', 'ABC#', '\u0421++', '\u0421#'):
            text = f'Изучал {name} но выбрал Python.'
            self.assertEqual(format_text(text, 'writer', prose), text)

    def test_quoted_question(self):
        prose = {'apps': {'writer': 'prose'}}
        raw = 'где найти «Settings»'
        expected = 'Где найти «Settings»?'
        for text in (raw, expected, 'Где найти «Settings?»', 'Он спросил «Готов?»'):
            with self.subTest(text=text):
                result = expected if text == raw else text
                self.assertEqual(format_text(text, 'writer', prose), result)
        self.assertEqual(format_text('  ' + raw + '  ', 'writer', prose), '  ' + expected + '  ')
        for mode in ('chat', 'literal'):
            self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), raw)

    def test_quoted_title(self):
        prose = {'apps': {'writer': 'prose'}}
        for raw, expected in (
            ('открой «Settings»', 'Открой «Settings».'),
            ('Открой «Settings»', 'Открой «Settings».'),
            ('  Выбери «Профиль 2»  ', '  Выбери «Профиль 2».  '),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, 'writer', prose), expected)
                self.assertEqual(format_text(expected, 'writer', prose), expected)
                for mode in ('chat', 'literal'):
                    self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), raw)

    def test_preserve_chto_case(self):
        for word, comma, tail in [('что', '', ''), ('Что', '', ''), ('ЧТО', '', ''), ('ЧТО', ',', '   ')]:
            raw = f'Думаю{comma} {word} сломало API{tail}'
            for mode in ('prose', 'chat', 'literal'):
                with self.subTest(raw=raw, mode=mode):
                    options = {'apps': {'writer': mode}}
                    expected = f'Думаю, {word} сломало API.{tail}' if mode == 'prose' else raw
                    result = format_text(raw, 'writer', options)
                    self.assertEqual(result, expected)
                    self.assertEqual(format_text(result, 'writer', options), expected)

    def test_comma_before_no_after_uppercase_cyrillic(self):
        for word in ('API ЦБ', '«ЦБ»', 'ВСЁ'):
            for comma in ('', ','):
                raw = f'Проверил {word}{comma} но ответа нет'
                for mode in ('prose', 'chat', 'literal'):
                    with self.subTest(raw=raw, mode=mode):
                        options = {'apps': {'writer': mode}}
                        expected = f'Проверил {word}, но ответа нет.' if mode == 'prose' else raw
                        result = format_text(raw, 'writer', options)
                        self.assertEqual(result, expected)
                        self.assertEqual(format_text(result, 'writer', options), expected)

    def test_lowercase_question_after_whitespace(self):
        question = 'почему упал GitHub Actions'
        for prefix in ('', '  ', '\t', '\n\n'):
            for ending in ('', '?', '  ', '?  '):
                raw = prefix + question + ending
                for mode in ('prose', 'chat', 'literal'):
                    with self.subTest(raw=raw, mode=mode):
                        options = {'apps': {'writer': mode}}
                        expected = raw
                        if mode == 'prose':
                            expected = prefix + 'Почему упал GitHub Actions?' + ending.lstrip('?')
                        result = format_text(raw, 'writer', options)
                        self.assertEqual(result, expected)
                        self.assertEqual(format_text(result, 'writer', options), expected)

    def test_question_with_leading_whitespace(self):
        question = 'Почему упал GitHub Actions'
        statement = 'Сегодня упал GitHub Actions'
        for prefix in ('', ' ', '\t', '\n\n'):
            for phrase, ending in ((question, '?'), (question + '?', ''), (statement, '.')):
                raw = prefix + phrase
                for mode in ('prose', 'chat', 'literal'):
                    with self.subTest(raw=raw, mode=mode):
                        expected = raw + ending if mode == 'prose' else raw
                        self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), expected)

    def test_comma_before_no_after_quoted_title(self):
        for comma in ('', ','):
            raw = f'Открыл «Remark»{comma} но окно зависло'
            for mode in ('prose', 'chat', 'literal'):
                expected = 'Открыл «Remark», но окно зависло.' if mode == 'prose' else raw
                with self.subTest(raw=raw, mode=mode):
                    self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), expected)

    def test_question_inside_quote_before_no(self):
        raw = 'Он спросил «Готов?» но ответа не дождался'
        self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': 'prose'}}), raw + '.')

    def test_comma_before_no_after_latin_letters_or_digits(self):
        prose = {'apps': {'writer': 'prose'}}
        for word in ('build', 'API', 'Python 3', 'GPT-5'):
            expected = f'Проверил {word}, но тесты упали.'
            for comma in ('', ','):
                raw = f'Проверил {word}{comma} но тесты упали'
                with self.subTest(raw=raw):
                    self.assertEqual(format_text(raw, 'writer', prose), expected)
                for mode in ('literal', 'chat'):
                    self.assertEqual(format_text(raw, 'writer', {'apps': {'writer': mode}}), raw)
        self.assertEqual(format_text('Ждал 5 но пришло 3', 'writer', prose), 'Ждал 5, но пришло 3.')
        raw = 'Проверил build НО тесты упали'
        self.assertEqual(format_text(raw, 'writer', prose), raw + '.')

    def test_vocabulary(self):
        cfg = {'vocabulary': {'код': 'code', 'код ревью': 'review', 'а+б': 'sum'}}
        self.assertEqual(format_text('Код ревью код кодер а+б', '', cfg), 'review code кодер sum')

    def test_modes(self):
        cfg = {'apps': {'kitty': 'literal', 'writer': 'prose', 'chat': 'chat'}, 'vocabulary': {'git': 'Git'}}
        self.assertEqual(format_text('git status', 'kitty', cfg), 'git status')
        self.assertEqual(format_text('думаю что можно но позже ', 'writer', cfg), 'Думаю, что можно, но позже. ')
        self.assertEqual(format_text('когда идём', 'writer', cfg), 'Когда идём?')
        self.assertEqual(format_text('Можно. ', 'chat', cfg), 'Можно ')
        self.assertEqual(format_text('Нет...', 'chat', cfg), 'Нет...')
        self.assertEqual(format_text('test --flag', '', {}), 'test --flag')

    def test_correction_language_symbols(self):
        cfg = {'corrections': True, 'apps': {'term': 'literal'}}
        for language in ('C++', 'C#'):
            raw = f'Пишу на {language}, ой, на Go'
            with self.subTest(language=language):
                self.assertEqual(format_text(raw, '', cfg), 'Пишу на Go')
                self.assertEqual(format_text(raw + '.', '', cfg), 'Пишу на Go.')
                self.assertEqual(format_text(f'Пишу на Go, ой, на {language}!', '', cfg),
                                 f'Пишу на {language}!')
                self.assertEqual(format_text(raw, 'term', cfg), raw)
                self.assertEqual(format_text(raw, '', {'corrections': False}), raw)
                for marker in ('\nой, ', ' ой,\n'):
                    multiline = raw.replace(' ой, ', marker)
                    self.assertEqual(format_text(multiline, '', cfg), multiline)
        for name in ('A+', 'C+++', 'C#12'):
            raw = f'Пишу на {name}, ой, на Go'
            self.assertEqual(format_text(raw, '', cfg), raw)

    def test_correction_stays_on_one_line(self):
        cfg = {'corrections': True}
        words = ['на', 'Python', 'Ой,', 'на', 'Go']
        for separator in ('\n', '\n\n', '\r\n', '\r\n\r\n'):
            for position in range(1, len(words)):
                raw = 'Пишу ' + ' '.join(words[:position]) + separator + ' '.join(words[position:])
                with self.subTest(raw=raw):
                    self.assertEqual(format_text(raw, '', cfg), raw)
        for separator in (' ', '\t', '\u00a0'):
            raw = 'Пишу ' + separator.join(['на', 'Python,', 'ой,', 'на', 'Go'])
            self.assertEqual(format_text(raw, '', cfg), 'Пишу на Go')
        raw = 'Пишу на Python ремарк новый абзац Ой, на Go'
        self.assertEqual(format_text(raw, '', dict(cfg, commands=True)),
                         'Пишу на Python\n\nОй, на Go')

    def test_commands(self):
        cfg = {'commands': True, 'corrections': True, 'apps': {'term': 'literal'}}
        raw = 'Встреча в пятницу, ой, в четверг ремарк новый абзац ремарк с большой буквы спасибо'
        self.assertEqual(format_text(raw, '', cfg), 'Встреча в четверг\n\nСпасибо')
        for app, opts in [('term',cfg), ('',{})]:
            self.assertEqual(format_text(raw, app, opts), raw)
        raw = 'Оставить. Убрать. Ремарк, удали последнее предложение. Дальше'
        self.assertEqual(format_text(raw, '', cfg), 'Оставить. Дальше')
        self.assertEqual(format_text('ой как хорошо', '', cfg), 'ой как хорошо')

    def test_delete_last_sentence(self):
        delete = 'Ремарк, удали последнее предложение.'
        for separator in ('\n\n', '\n', '  ', ' '):
            with self.subTest(separator=separator):
                kept = f'Git готов.{separator}API работает.'
                raw = f'{kept} Убрать. {delete} Дальше'
                self.assertEqual(format_text(raw, '', {'commands': True}), kept + ' Дальше')

        for raw, expected in [
            (f'Оставить. Убрать. {delete}', 'Оставить.'),
            (f'Убрать. {delete} Дальше', 'Дальше'),
            (f'Оставить. Раз. Два. {delete} {delete} Дальше', 'Оставить. Дальше'),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, '', {'commands': True}), expected)

    def test_technical(self):
        cfg = {'technical': True}
        self.assertEqual(format_text('запусти гид и проверь статус', '', cfg), 'запусти Git и проверь статус')
        self.assertEqual(format_text('статус пулреквест', '', cfg), 'статус pull request')
        self.assertEqual(format_text('пул реквестов', '', cfg), 'пул реквестов')
        self.assertEqual(format_text('пулреквест', '', {}), 'пулреквест')
        for original in ('Гид покажет путь', 'запусти гид по городу', 'запусти гид и послушай'):
            self.assertEqual(format_text(original, '', cfg), original)

    def test_context(self):
        from formatting import join_context, field_tail
        self.assertEqual(join_context('привет', '.'), ' Привет')
        self.assertEqual(join_context('да', 'а'), ' да')
        self.assertEqual(join_context('да', ' '), 'да')
        self.assertEqual(join_context('да', '('), 'да')
        self.assertEqual(join_context('да', '\n'), 'Да')
        self.assertEqual(field_tail({'class':'kitty'}, ['writer']), '')


class DictationCleanup(unittest.TestCase):
    def test_unknown_spacing(self):
        for raw, expected in (
            ('Куда <unk> класть?', 'Куда класть?'), ('Вот<unk>текст', 'Вот текст'),
            ('<UNK>. Да <unk>!', 'Да!'), ('Нет, <unk>, не так.', 'Нет, не так.'),
            ('Кто <unk> <unk>?', 'Кто?'), ('Пример, <unk>.', 'Пример.'),
            ('А.\n<unk> Б.', 'А.\nБ.'), ('x  y  < unk >  z', 'x  y z'),
            ('<unk>, <unk>.', ''), ('<unk><unk>', ''),
            ('<b>текст</b> <unknown> unk <unk>', '<b>текст</b> <unknown> unk'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, '', {}), expected)
                self.assertEqual(format_text(raw, 'term', {'apps': {'term': 'literal'}}), expected)

    def test_unknown_before_dictionary(self):
        self.assertEqual(format_text('Проверь <unk> гитхаб.', '', {'technical': True}), 'Проверь GitHub.')

    def test_new_request(self):
        for raw, expected in (
            ('Готово. Можешь открыть? Ой, точнее, не так. можешь сохранить?', 'Готово. Можешь сохранить?'),
            ('Оставь две копии, ой нет не так, оставь не больше одной.', 'Оставь не больше одной.'),
            ('Там больше не было старых писем, в смысле, нет, нет, не так, чтобы были только мои.',
             'Чтобы были только мои.'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, '', {'corrections': True}), expected)
                self.assertEqual(format_text(raw, '', {}), raw)
                self.assertEqual(format_text(raw, 'term', {'corrections': True, 'apps': {'term': 'literal'}}), raw)

    def test_keep_main_clause(self):
        for cue in [', в смысле, нет, нет, не так, чтобы', '. В смысле нет. Нет, не так. Чтобы',
                    ' в смысле нет нет не так чтобы', ', нет-нет, не так — чтобы']:
            with self.subTest(cue=cue):
                raw = 'Я хочу, чтобы не было старых писем' + cue + ' были только мои.'
                self.assertEqual(format_text(raw, '', {'corrections': True}), 'Я хочу, чтобы были только мои.')

    def test_do_not_guess(self):
        for raw in ('Я не так понял.', 'Нет, нет, не так быстро.', 'Я не хочу, чтобы ты уходил.',
                    'Можешь открыть. Ой, не так.', 'Можешь открыть. Нет, не так. Давай подумаем.',
                    'Можешь удалить? Нет, не так. Можешь повторить?',
                    'Давай обсудим.\nОй, не так, давай отложим.',
                    '«Перенеси на вечер, ой, не так, перенеси на утро».',
                    'Цитирую: давай сюда, ой, не так, давай туда.'):
            with self.subTest(raw=raw):
                self.assertEqual(format_text(raw, '', {'corrections': True}), raw)
