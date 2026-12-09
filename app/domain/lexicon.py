import re
import unicodedata


PARTS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
STOP_WORDS = {"a", "and", "for", "reference", "fan", "of", "the", "find"}


def normalize(raw):
    normalized = unicodedata.normalize("NFKD", raw).casefold()
    clean = "".join(letter for letter in normalized if not unicodedata.combining(letter))
    tokens = []
    for component in PARTS.findall(clean):
        if component[0].isascii():
            tokens.append(component)
        else:
            tokens.extend(component)
    return tuple(tokens)


def phrase_index(lexicon):
    phrases = {}
    for canonical, aliases in lexicon.items():
        if not isinstance(aliases, list) or not aliases:
            raise ValueError("每种纹样至少需一个别称")
        for alias in aliases:
            if not isinstance(alias, str) or not alias.strip():
                raise ValueError("别称须为非空文字")
            key = normalize(alias)
            if not key:
                raise ValueError("别称须能拆出文字或罗马字")
            existing = phrases.get(key)
            if existing is not None and existing != canonical:
                raise ValueError(f"别称已有归属：{alias}")
            phrases[key] = canonical
    return phrases


def recognize(query, lexicon):
    return scan(normalize(query), phrase_index(lexicon))


def scan(tokens, phrases):
    """按最长优先把已归一化的词元扫成规范纹样，返回命中与未识别片段。"""
    possible_lengths = sorted({len(key) for key in phrases}, reverse=True)
    found, uncovered, span = [], [], []
    position = 0
    while position < len(tokens):
        match = next((tokens[position:position + length] for length in possible_lengths
                      if position + length <= len(tokens) and tokens[position:position + length] in phrases),
                     None)
        if match:
            if span:
                uncovered.append(_display(span))
                span.clear()
            canonical = phrases[match]
            found.append({"phrase": _display(match), "term": canonical})
            position += len(match)
        else:
            token = tokens[position]
            if token in STOP_WORDS:
                if span:
                    uncovered.append(_display(span))
                    span.clear()
            else:
                span.append(token)
            position += 1
    if span:
        uncovered.append(_display(span))
    return found, sorted(set(uncovered))


def _display(tokens):
    out = ""
    previous_ascii = False
    for token in tokens:
        current_ascii = token.isascii()
        out += (" " if out and (current_ascii or previous_ascii) else "") + token
        previous_ascii = current_ascii
    return out
