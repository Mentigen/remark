"""Local, literal vocabulary and per-window formatting, off by default."""
import json
import os
from pathlib import Path
import re


def settings():
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    try:
        data = json.loads((root/'remark-linux'/'preferences.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def format_text(text, app, options):
    apps = options.get('apps')
    mode = apps.get(app) if isinstance(apps, dict) else None
    if mode == 'literal':
        return text
    if options.get('technical') is True:
        text = re.sub(r'(?i)\bпул+[- ]?реквест\b', 'pull request', text)
        text = re.sub(r'(?i)\b(запусти|запустить) +гид(?= +(?:и +(?:проверь|открой)|status|pull|push|fetch|diff|log)\b)', r'\1 Git', text)
    text = spoken(text, options)
    vocab = options.get('vocabulary')
    if isinstance(vocab, dict):
        terms = {k.lower(): v for k, v in vocab.items()
                 if k and isinstance(v, str) and v and not any(ord(c) < 32 for c in v)}
        if terms:
            keys = sorted(terms, key=len, reverse=True)
            pattern = r'(?<!\w)(?:' + '|'.join(map(re.escape, keys)) + r')(?!\w)'
            text = re.sub(pattern, lambda m: terms.get(m[0].lower(), m[0]), text, flags=re.I)
    if mode not in ('chat', 'prose') or not text.strip():
        return text
    body = text.rstrip()
    suffix = text[len(body):]
    if mode == 'chat':
        body = re.sub(r'(?<=[а-яё])\.$', '', body)
    else:
        body = re.sub(r'(?i)\b(думаю|считаю|знаю|уверен|уверена)([ \u00a0]+)(что)\b', r'\1,\2\3', body)
        body = re.sub(r'([а-яёА-ЯЁA-Za-z0-9]»?|(?<!\w)\x43(?:\+\+|#)) +но +', r'\1, но ', body)
        first = len(body) - len(body.lstrip())
        if body[first].islower() and not re.compile(r'iOS\b').match(body, first):
            body = body[:first] + body[first].upper() + body[first + 1:]
        ending = body.removesuffix('»')
        if ending[-1:].isalnum() or re.search(r'(?<!\w)\x43(?:\+\+|#)$', ending):
            question = re.match(r'(?i)^(когда|где|почему|зачем|кто|сколько)\b', body.lstrip())
            body += '?' if question else '.'
    return body + suffix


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
    if options.get('corrections') is True:
        text = re.sub(r'(?i)\b(в|на|к)[ \t\u00a0]+(?:C\+\+|C#|\w+)[,]?[ \t\u00a0]+ой[,]?[ \t\u00a0]+\1[ \t\u00a0]+(\w+)\b',
                      r'\1 \2', text)
    return text


def join_context(body, preceding):
    if not body or not preceding or body[0].isspace():
        return body
    last = preceding[-1]
    if last in '.!?\n' and body[0].islower() and not re.match(r'iOS\b', body):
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
