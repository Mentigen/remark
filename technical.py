"""Offline Russian technical names. The index contains only shipped vocabulary."""
from functools import lru_cache
from pathlib import Path
import re
import string
import time


# Common ASR spellings for English and Russian readings of Latin initials.
_ALPHABETS = (
    'эй би си ди и эф джи эйч ай джей кей эл эм эн оу пи кью ар эс ти ю ви дабл-ю икс уай зи',
    'эй би си ди и эф джи эйч ай джей кей эль эм эн о пи кью эр эс ти ю ви дабл-ю икс вай зет',
    'а бэ цэ дэ е эф гэ аш и йот ка эль эм эн о пэ ку эр эс тэ у вэ дубль-вэ икс игрек зет',
    'а бэ си дэ е эф джи аш ай джей ка эл эм эн о пэ кью эр эс тэ ю вэ дабл-ю икс игрек зэт',
)
_DIGITS = 'ноль один два три четыре пять шесть семь восемь девять'.split()
_WORD = re.compile(r'\w+(?:[.-]\w+)*')
_GAP = re.compile(r'[ \t]+')
_LITERAL = re.compile(
    r'''[«»“”„"`@/\\$<>{}\[\]_=|]|(?<!\w)'|'(?!\w)|\w+\.\w+|--\w|'''
    r'\b(?:дословно|цитата|цитирую|буквально|слово|напиши команду)\b|'
    r'^\s*(?:sudo|git|curl|docker|ssh|systemctl|npm|pip|python3?|echo|ls|cd|rm)\s+(?=[a-z0-9.-])', re.I | re.M)


def protected(text):
    return bool(_LITERAL.search(text))


def _spellings(name):
    key = name.lower().replace('-', '')
    for row in _ALPHABETS:
        letters = dict(zip(string.ascii_lowercase + string.digits, row.split() + _DIGITS))
        parts = [letters[ch] for ch in key]
        # Short strings of Russian function words are much more likely to be prose.
        short = sum(len(part) == 1 for part in parts)
        if (len(parts) < 3 and short) or (len(parts) <= 4 and short >= 2):
            continue
        phrase = ' '.join(parts).replace('-', ' ')
        yield phrase
        if key.isalpha():
            joined = phrase.replace(' ', '')
            if len(joined) >= 5:
                yield joined
            if len(key) >= 3 and not short:
                yield '-'.join(parts)


def entries():
    path = Path(__file__).with_name('technical-ru.txt')
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        if line.startswith('@'):
            for name in line[1:].split():
                for spoken in _spellings(name):
                    yield spoken, name
        else:
            name, *aliases = line.split('|')
            for alias in aliases:
                yield alias, name


# Require positive evidence for homonyms. A contrary cue always wins, even
# when the preceding successful dictation mentioned that product.
_CONTEXT = {
    'Python': ('питон питоне питона питону питоном',
               r'код|скрипт\w*|программи\w*|интерпретатор\w*|pip|библиотек\w*|язык\w*|django|fastapi',
               r'зме\w*|зоопарк\w*|террариум\w*|пресмыкающ\w*'),
    'Redis': ('редис редисом редисе редиса редису',
              r'к[эе]ш\w*|докер|docker|контейнер\w*|сервер\w*|баз[аеуы]|rabbitmq|рэббит|postgres',
              r'салат\w*|овощ\w*|огород\w*|огур\w*|грядк\w*|купи\w*'),
    'Codex': ('кодекс кодексе кодекса кодексу кодексом',
              r'запусти|перезапусти|терминал\w*|openai|агент\w*|cli|репозитори\w*|плагин\w*|github',
              r'закон\w*|юрист\w*|стать\w*|рф|чести|налогов\w*|уголов\w*|трудов\w*|гражданск\w*|семейн\w*'),
    'Claude': ('клод клоде клодом клода', r'антропик|anthropic|соннет|опус|нейросет\w*|модел\w*|промпт\w*',
               r'моне|художник\w*|жан|ван дамм'),
    'Zoom': ('зум', r'созвон\w*|конференци\w*|видеосвяз\w*|встреч\w*|звонок',
             r'камер\w*|увелич\w*|объектив\w*'),
    'Rust': ('раст', r'компилятор\w*|язык\w*|программирован\w*|cargo|код|rustup', r'игр\w*'),
    'Java': ('джава', r'язык\w*|код|программи\w*|спринг|сборк\w*|сервер\w*', r'остров\w*|кофе'),
}
_BLOCK = {
    'Remark': r'эрих|мария|автор\w*|писател\w*|книг\w*|роман\w*|литератур\w*|написал\w*|чита\w*|театр\w*',
    'Docker': r'грузчик\w*|портов\w*|моряк\w*|професси\w*',
    'API': r'пч[её]л\w*|пасек\w*',
}
_FOLLOW_UP = re.compile(r'\b(?:проверь|запусти|закрой|открой|обнови|настрой|установи|перезапусти)\b', re.I)


def _contains(sentence, pattern):
    return re.search(r'\b(?:' + pattern + r')\b', sentence, re.I)


class RecentTerms:
    """One window, fixed product IDs only. Never retain editable text or audio."""
    def __init__(self):
        self._scope = None
        self._until = {}

    def active(self, scope):
        if scope != self._scope:
            self._until.clear()
            self._scope = scope
        now = time.monotonic()
        self._until = {name: end for name, end in self._until.items() if end > now}
        return frozenset(self._until)

    def note(self, scope, text):
        self.active(scope)
        if not protected(text):
            for name in _CONTEXT:
                if re.search(r'\b' + name + r'\b', text):
                    self._until[name] = time.monotonic() + 240


@lru_cache(maxsize=1)
def _index():
    aliases = {}
    for spoken, name in entries():
        if aliases.setdefault(spoken, name) != name:
            aliases[spoken] = None  # Do not guess between colliding letter readings.
    for name, (words, _, _) in _CONTEXT.items():
        for word in words.split():
            aliases[word] = name
    root = {}
    for spoken, name in aliases.items():
        if name:
            node = root
            for word in spoken.split():
                node = node.setdefault(word, {})
            node[None] = name
    return root


def _allowed(name, alias, sentence, recent):
    if name in _BLOCK and _contains(sentence, _BLOCK[name]):
        return False
    if name not in _CONTEXT or alias.lower() not in _CONTEXT[name][0].split():
        return True
    _, positive, negative = _CONTEXT[name]
    return not _contains(sentence, negative) and (
        _contains(sentence, positive) or (name in recent and _FOLLOW_UP.search(sentence)))


def _sentence(text, recent):
    # Match the longest phrase, never across punctuation. Replacements are not
    # fed back into the matcher (not even for mixed English/Russian names).
    tokens = list(_WORD.finditer(text))
    result = []
    start = i = 0
    root = _index()
    while i < len(tokens):
        first = tokens[i].start()
        node, match = root, None
        for j in range(i, len(tokens)):
            if j > i and not _GAP.fullmatch(text, tokens[j-1].end(), tokens[j].start()):
                break
            node = node.get(tokens[j].group().lower())
            if not node:
                break
            if None in node:
                match = (j, node[None])
        if not match:
            i += 1
            continue
        last, name = match
        end = tokens[last].end()
        if _allowed(name, text[first:end], text, recent):
            result.extend((text[start:first], name))
            start = end
        i = last + 1
    return ''.join(result) + text[start:]


def expand(text, recent=()):
    if not text or protected(text):
        return text
    text = re.sub(r'(?i)\bпул+[- ]?реквест\b', 'pull request', text)
    text = re.sub(r'(?i)\b(запусти|запустить) +гид(?= +(?:и +(?:проверь|открой)|status|pull|push|fetch|diff|log)\b)',
                  r'\1 Git', text)
    return re.sub(r'[^.!?\n]+', lambda m: _sentence(m.group(), recent), text)
