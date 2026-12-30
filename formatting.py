"""Local, literal vocabulary and per-window formatting, off by default."""
import json
import os
from pathlib import Path
import re

import technical


def settings():
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    try:
        data = json.loads((root/'remark-linux'/'preferences.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def app_mode(app, options):
    apps = options.get('apps')
    return apps.get(app) if isinstance(apps, dict) else None


def technical_enabled(app, options):
    return options.get('technical') is True and app_mode(app, options) != 'literal'


# Parakeet vocabulary ID 0. Match the placeholder, not a spoken 'unk' or other tags.
_UNKNOWN = re.compile(r'(?i)(?<![ \t])([,;:]?)[ \t]*(?:<[ \t]*unk[ \t]*>[ \t]*([,.;:!?…]+[ \t]*)?)+')


def clean_unknown(text):
    """Remove only ASR gaps and the whitespace immediately adjacent to them."""
    if not text or '<' not in text:
        return text

    def gap(match):
        left = text[match.start()-1] if match.start() else '\n'
        right = text[match.end()] if match.end() < len(text) else '\n'
        if left in '\r\n([{«“':
            return ''
        mark = (match[2] or match[1]).rstrip()
        if left in '.!?…':
            mark = ''
        if right in '\r\n,.;:!?…)]}»”':
            return mark
        # Never fuse two words, or guess what the speaker meant.
        return mark + ' '

    return _UNKNOWN.sub(gap, text)


def format_text(text, app, options, *, recent=()):
    text = clean_unknown(text)
    mode = app_mode(app, options)
    if mode == 'literal':
        return text
    use_terms = options.get('technical') is True and not technical.protected(text)
    text = spoken(text, options)
    text = _vocabulary(text, options.get('vocabulary'), use_terms, recent)
    if mode not in ('chat', 'prose') or not text.strip():
        return text
    body = text.rstrip()
    suffix = text[len(body):]
    if mode == 'chat':
        body = re.sub(r'(?<=[а-яё])\.$', '', body)
    else:
        body = re.sub(r'(?i)\b(думаю|считаю|знаю|уверен|уверена) +(что)\b', r'\1, \2', body)
        body = re.sub(r'([а-яёА-ЯЁA-Za-z0-9]»?|(?<!\w)\x43(?:\+\+|#)) +но +', r'\1, но ', body)
        first = len(body) - len(body.lstrip())
        if body[first].islower() and not re.compile(r'iOS\b').match(body, first):
            body = body[:first] + body[first].upper() + body[first + 1:]
        ending = body.removesuffix('»')
        if ending[-1:].isalnum() or re.search(r'(?<!\w)\x43(?:\+\+|#)$', ending):
            question = re.match(r'(?i)^(когда|где|почему|зачем|кто|сколько)\b', body.lstrip())
            body += '?' if question else '.'
    return body + suffix


def _vocabulary(text, vocab, use_terms, recent):
    def expand(fragment):
        return technical.expand(fragment, recent) if use_terms else fragment

    if isinstance(vocab, dict):
        terms = {k.lower(): v for k, v in vocab.items()
                 if k and isinstance(v, str) and v and not any(ord(c) < 32 for c in v)}
        if terms:
            keys = sorted(terms, key=len, reverse=True)
            pattern = r'(?<!\w)(?:' + '|'.join(map(re.escape, keys)) + r')(?!\w)'
            # Keep custom phrases and their replacements out of the built-in matcher.
            result = []
            pos = 0
            for match in re.finditer(pattern, text, flags=re.I):
                result.append(expand(text[pos:match.start()]))
                result.append(terms.get(match[0].lower(), match[0]))
                pos = match.end()
            return ''.join(result) + expand(text[pos:])
    return expand(text)


# Explicit retractions only. Parakeet can put sentence boundaries inside the cue.
_PAUSE = r'[ \t,.!…:–—-]+'
_RETRACTION = re.compile(r'(?i)\b(?:(?:в[ \t]+смысле|ой|нет|точнее|вернее)' + _PAUSE +
                         r'){1,4}не[ \t]+так\b' + _PAUSE + r'(?=[а-яё])')
_LEAD = re.compile(r'(?i)(?:чтобы?|можешь|можете|можно|давай(?:те)?|я (?:хочу|имела? в виду)|'
                   r'мне (?:нужно|надо)|(?:оставь|поставь|добавь|открой|сделай|проверь|запиши|'
                   r'перенеси|отправь|покажи|убери|напиши|удали)(?:те)?)\b')
_EXISTENTIAL = re.compile(r'(?i)^(?:то есть[, \t]+)?(?:там |здесь |у (?:меня|нас) )?(?:больше )?'
                          r'(?:не )?(?:было|были|была|был|остались|осталось)\b')


def _repair_retractions(text):
    """Keep the new wording when both sides identify a short, local restart."""
    result = []
    pos = 0
    for cue in _RETRACTION.finditer(text):
        new = text[cue.end():cue.end() + 120]
        lead = _LEAD.match(new)
        if not lead or not re.match(r'[, \t]+\w', new[lead.end():]):
            continue
        # Do not mistake a dialogue ("...? Нет, не так") for a restart.
        # An explicit "ой, ..." can also retract a spoken question.
        left = text[max(pos, cue.start() - 240):cue.start()]
        boundary = ' \t,.!…–—-' + ('?' if cue[0].lower().startswith('ой') else '')
        trimmed = left.rstrip(boundary)
        old = re.split(r'[.!?…;:\r\n]', trimmed)[-1].lstrip()
        if not old or len(old) > 160:
            continue
        start = cue.start() - (len(left) - len(trimmed)) - len(old)
        if lead[0].lower() in ('чтобы', 'чтоб'):
            # Keep the main clause ("Сделай так, ..."). A standalone negative
            # existential can be restarted with an explicit "чтобы были ...".
            anchors = list(re.finditer(r'(?i)\bчтобы?\b', old))
            if anchors:
                start += anchors[-1].start()
                old = old[anchors[-1].start():]
            elif not (_EXISTENTIAL.match(old) and _EXISTENTIAL.match(new[lead.end():].lstrip())):
                continue
        else:
            first = _LEAD.match(old)
            if not first or first[0].lower() != lead[0].lower():
                continue
        if len(old.split()) < 2 or re.search(r'(?i),\s*(?:а|но|и|затем|потом)\b', old):
            continue
        result.append(text[pos:start])
        result.append(new[0].upper() if old[0].isupper() else new[0].lower())
        pos = cue.end() + 1
    return ''.join(result) + text[pos:]


def spoken(text, options):
    if options.get('commands') is True:
        text = re.sub(r'(?i)\bремарк[,]?\s+с большой буквы\s+(\w)',
                      lambda m: m[1].upper(), text)
        text = re.sub(r'(?i)[ \t]*\bремарк[,]?\s+новый абзац\b[.,]?[ \t]*', '\n\n', text)
        pieces = re.split(r'(?i)\bремарк[,]?\s+удали последнее предложение\b[.,]?', text)
        text = pieces[0]
        for rest in pieces[1:]:
            end = 0
            for boundary in re.finditer(r'(?<=[.!?])\s+', text.rstrip()):
                end = boundary.start()
            text = ' '.join(filter(None, (text[:end], rest.lstrip())))
    if options.get('corrections') is True and not technical.protected(text):
        text = _repair_retractions(text)
        text = re.sub(r'(?i)\b(в|на|к)[ \t\u00a0]+(?:C\+\+|C#|\w+)[,]?[ \t\u00a0]+ой[,]?[ \t\u00a0]+\1[ \t\u00a0]+(\w+)\b',
                      r'\1 \2', text)
    return text


def join_context(body, preceding):
    if not body or not preceding or body[0].isspace():
        return body
    last = preceding[-1]
    if last in '.!?\n' and body[0].islower():
        body = body[0].upper() + body[1:]
    if last.isspace() or last in '([{«/' or body[0] in '.,;:!?)]}»':
        return body
    return ' ' + body


def field_tail(target, allowed):
    """Use AT-SPI only for explicitly allowed text editors, never a password field."""
    if not isinstance(allowed, list) or target.get('class') not in allowed:
        return ''
    import subprocess
    import sys
    try:
        r = subprocess.run(['/usr/bin/python3', '-I', str(Path(__file__).with_name('cursor.py')),
                            str(target['pid'])], timeout=.35, capture_output=True)
        return r.stdout.decode() if r.returncode == 0 else ''
    except (OSError, KeyError, UnicodeError, subprocess.SubprocessError):
        return ''
