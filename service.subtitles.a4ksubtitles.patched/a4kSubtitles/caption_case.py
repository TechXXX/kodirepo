# -*- coding: utf-8 -*-
"""Turn all-caps subtitle lines into normal sentence case.

US broadcast captions are often written entirely in capitals, with `>>` (and
`>>>`) marking a speaker change, and one sentence rolled over several short
cues. Two uses:

- Before an AI translation, the English source is sentence-cased
  (`calmed_source_copy`, and `calm_srt_text` for the embedded-track chunks).
  The AI then reads normal English and, as it corrects its input, gives names
  their capitals back ("Christian", "Dateline"); the instruction in
  `instructions.txt` alone was ignored on a 10-line chunk.
- After it, the same pass is the safety net for lines that still come back in
  capitals. It only runs on a4k's own AI translations, never on downloaded
  subtitles shown as they are: without the AI, names cannot be told apart and
  lose their capitals too ("christian").

A cue counts as shouting when it has at least 4 letters and at least 80% of them
are capitals. Shouting cues are lowercased, with a capital at the start of each
sentence (also when the sentence started in an earlier cue), Dutch `IJ` kept as a
pair, a short list of acronyms kept, and `>>`/`>>>` turned into `- `. Other cues
are left exactly as they are; they still tell where a sentence ends.

Imports nothing from a4k, so every module may use it.
"""

import re

MIN_LETTERS = 4
UPPER_RATIO = 0.8

ACRONYMS = {
    'ABC', 'BBC', 'CBS', 'CEO', 'CIA', 'CNN', 'DNA', 'EU', 'FBI', 'GPS', 'HBO', 'ICU', 'NASA', 'NBC',
    'NFL', 'NYPD', 'LAPD', 'OK', 'TV', 'UK', 'USA', 'VS', 'DJ', 'ID', 'PR', 'DA', 'MTV', 'SUV', 'GSM',
}

_TIMING = re.compile(r'^\s*\d+:\d+:\d+[,.]\d+\s*-->')
_SPEAKER = re.compile(r'^\s*>{2,}\s*')
_SENTENCE_END = re.compile(r'[.!?…]["\'”’)\]]*$')
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_TAG = re.compile(r'(<[^>]*>|\{[^}]*\})')


def is_shouting(text):
    letters = [char for char in _TAG.sub('', text) if char.isalpha()]
    if len(letters) < MIN_LETTERS:
        return False
    return sum(1 for char in letters if char.isupper()) >= UPPER_RATIO * len(letters)


def _ends_sentence(text):
    stripped = _TAG.sub('', text).strip()
    return not stripped or bool(_SENTENCE_END.search(stripped))


def _capitalize(word):
    if word[:2].lower() == 'ij':
        return 'IJ' + word[2:]
    return word[:1].upper() + word[1:]


def _calm_line(line, capitalize_next):
    """One text line of a shouting cue. Returns the line and whether the next word starts a sentence."""
    speaker = _SPEAKER.match(line)
    if speaker:
        line = '- ' + line[speaker.end():]
        capitalize_next = True
    parts = _TAG.split(line)
    out = []
    for part in parts:
        if _TAG.fullmatch(part or ''):
            out.append(part)
            continue
        pieces = []
        position = 0
        for match in _WORD.finditer(part):
            between = part[position:match.start()]
            pieces.append(between)
            if re.search(r'[.!?…]', between):
                capitalize_next = True
            word = match.group(0)
            if word.upper() in ACRONYMS and word.isupper():
                pieces.append(word)
            else:
                word = word.lower()
                pieces.append(_capitalize(word) if capitalize_next else word)
            capitalize_next = False
            position = match.end()
        tail = part[position:]
        pieces.append(tail)
        if re.search(r'[.!?…]', tail):
            capitalize_next = True
        out.append(''.join(pieces))
    return ''.join(out), capitalize_next


def calm_cue_texts(texts, capitalize_first=True):
    """Sentence-case the shouting cues of `texts` (in playback order). Returns (texts, changed count).

    `capitalize_first` False: the first cue continues a sentence from before `texts`.
    """
    result = []
    changed = 0
    capitalize_next = capitalize_first
    for text in texts:
        if is_shouting(text):
            lines = []
            for line in text.split('\n'):
                calmed, capitalize_next = _calm_line(line, capitalize_next)
                lines.append(calmed)
            calmed_text = '\n'.join(lines)
            if calmed_text != text:
                changed += 1
            result.append(calmed_text)
        else:
            result.append(text)
        capitalize_next = _ends_sentence(text)
    return result, changed


def ends_sentence(text):
    """True when the cue text ends a sentence (or is empty), so the next cue starts with a capital."""
    return _ends_sentence(text)


def first_shouting_sample(text, limit=60):
    """The first all-caps cue text of an SRT document, on one line and cut short, for the log."""
    for block in re.split(r'(?:\r?\n){2,}', text):
        lines = block.splitlines()
        timing = next((i for i, line in enumerate(lines) if _TIMING.match(line)), None)
        if timing is None:
            continue
        cue = ' / '.join(lines[timing + 1:])
        if is_shouting(cue):
            return cue[:limit]
    return ''


def calm_srt_text(text, capitalize_first=True):
    """Sentence-case the shouting cues of an SRT document. Returns (text, changed count)."""
    newline = '\r\n' if '\r\n' in text else '\n'
    blocks = re.split(r'(?:\r?\n){2,}', text.strip('\r\n'))
    heads, texts = [], []
    for block in blocks:
        lines = block.splitlines()
        timing = next((i for i, line in enumerate(lines) if _TIMING.match(line)), None)
        if timing is None:
            heads.append(lines)
            texts.append(None)
            continue
        heads.append(lines[:timing + 1])
        texts.append('\n'.join(lines[timing + 1:]))
    calmed, changed = calm_cue_texts([t for t in texts if t is not None], capitalize_first)
    if not changed:
        return text, 0
    calmed_iter = iter(calmed)
    out = []
    for head, original in zip(heads, texts):
        if original is None:
            out.append(newline.join(head))
        else:
            body = next(calmed_iter)
            out.append(newline.join(head + (body.split('\n') if body else [])))
    return (newline * 2).join(out) + newline, changed


def calm_srt_file(core, path):
    """Rewrite an SRT file with its shouting cues sentence-cased. Returns the changed cue count."""
    try:
        with open(path, 'rb') as handle:
            raw = handle.read()
    except (IOError, OSError):
        return 0
    bom = raw.startswith(b'\xef\xbb\xbf')
    text = raw.decode('utf-8-sig', 'surrogateescape')
    calmed, changed = calm_srt_text(text)
    if changed:
        with open(path, 'wb') as handle:
            handle.write((b'\xef\xbb\xbf' if bom else b'') + calmed.encode('utf-8', 'surrogateescape'))
        core.logger.debug('Calmed %s all-caps subtitle lines | first=%s | file=%s' % (changed, first_shouting_sample(text), path))
    return changed


def calmed_source_copy(core, path, folder):
    """The subtitle to give the AI translator: `path`, or a sentence-cased copy in `folder` when it shouts.

    The copy keeps the file name (the translator may use it as the title) and lives outside a4k's
    temp folder, where the service would take it for a new subtitle.
    """
    try:
        with open(path, 'rb') as handle:
            text = handle.read().decode('utf-8-sig', 'surrogateescape')
    except (IOError, OSError):
        return path
    calmed, changed = calm_srt_text(text)
    if not changed:
        return path
    try:
        if not core.os.path.isdir(folder):
            core.os.makedirs(folder)
        copy = core.os.path.join(folder, core.os.path.basename(path))
        with open(copy, 'wb') as handle:
            handle.write(calmed.encode('utf-8', 'surrogateescape'))
    except (IOError, OSError) as exc:
        core.logger.debug('All-caps English source kept as it is: %s' % exc)
        return path
    core.logger.debug('English source in all caps: sentence-cased %s lines before translating | file=%s' % (changed, copy))
    return copy
