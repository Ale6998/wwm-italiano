"""Controlli sulle traduzioni: segnaposto e codici da preservare (vedi docs/segnaposto.md),
caratteri CJK, termini del glossario, testo non tradotto e lunghezza."""

import re
from collections import Counter

BLOCKING: frozenset[str] = frozenset({"empty", "tokens", "newlines", "cjk", "glossary", "untranslated"})

# Ordine delle alternative: a parità di inizio vince la prima. Ogni carattere appartiene al più a un solo codice.
_TOKEN = re.compile(
    r"(?P<tag></?(?:TEXT|IMAGE|LINK)\b[^<>]*>)"
    r"|(?P<link><(?P<label>[^<>|]*?)(?P<code>(?: ?\d+)?\|[^<>]*)>)"
    r"|(?P<chiocciola>@[tT]?\[[^\]]*\])"
    r"|(?P<dollaro>\$link\{[^$]*\$|\$[A-Z_]+:[^$]*\$|\$T\(\d+\)|\$[A-Z]+_[A-Z0-9_]*|\$[A-Z]\d+(?:\.\d+)?|\$[A-Z](?![a-z]))"
    # Collegamento dinamico $link...^id^$: testa e coda sono token, i codici interni sono token propri.
    r"|(?P<linkdinamico>\$link(?=[^$]*\^\d+\^\$))"
    r"|(?P<codadinamica>\^\d+\^\$)"
    r"|(?P<graffe>\{\{|\}\})"
    r"|(?P<graffa>\{[^{}]*\})"
    r"|(?P<printf>%%|%[-+0]*\d*(?:\.\d+)?[sdfiuxXeEgGc](?![A-Za-z]))"
    r"|(?P<colore>#(?:[0-9a-f]{6}|[0-9A-F]{6}|[A-Z]))"
    r"|(?P<quadre>\[[A-Z0-9_]+\])"
    r"|(?P<sequenza>\\[A-Za-z\"'])"
    r"|(?P<barra>\|)"
    r"|(?P<minore><)"
    r"|(?P<maggiore>>)"
)
_CJK = re.compile(r"[　-〿぀-ヿ㐀-䶿一-鿿豈-﫿＀-￯]")
_WORD = re.compile(r"[^\W\d_]{2,}")


def _scan(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    """Restituisce i segnaposto trovati in ordine e le loro posizioni nel testo.

    Per un collegamento con codici il token è il codice (da `|` o dal numero prima di `|` fino a `>`)
    più il `<` che lo apre: il nome visibile non è un token.
    """
    tokens: list[str] = []
    spans: list[tuple[int, int]] = []
    for match in _TOKEN.finditer(text):
        if match.group("link") is not None:
            # Il nome visibile (label) resta libero: si traduce e conta come testo.
            tokens.append("<")
            tokens.append(match.group("code") + ">")
            spans.append((match.start(), match.start() + 1))
            spans.append((match.start("code"), match.end()))
        else:
            tokens.append(match.group(0))
            spans.append(match.span())
    return tokens, spans


def tokens(text: str) -> list[str]:
    return _scan(text)[0]


def masked(text: str) -> str:
    """Il testo con i segnaposto sostituiti da spazi: restano solo le parole visibili."""
    chars = list(text)
    for start, end in _scan(text)[1]:
        for index in range(start, end):
            chars[index] = " "
    return "".join(chars)


def _whole_word(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)")


def _check_empty(source: str, italian: str) -> bool:
    return bool(source.strip()) and not italian.strip()


def _check_tokens(source: str, italian: str) -> bool:
    return Counter(tokens(source)) != Counter(tokens(italian))


def _check_newlines(source: str, italian: str) -> bool:
    return any(source.count(c) != italian.count(c) for c in "\n\r\t")


def _check_cjk(source: str, italian: str) -> bool:
    return bool(set(_CJK.findall(italian)) - set(_CJK.findall(source)))


def _check_glossary(source: str, italian: str, keep: list[str]) -> bool:
    visible_source = masked(source)
    visible_italian = masked(italian)
    return any(
        _whole_word(term).search(visible_source) and not _whole_word(term).search(visible_italian)
        for term in keep
    )


def _check_untranslated(source: str, italian: str, keep: list[str]) -> bool:
    if italian.strip() != source.strip():
        return False
    remaining = masked(source)
    for term in keep:
        remaining = _whole_word(term).sub(" ", remaining)
    return len(_WORD.findall(remaining)) >= 3


def _check_length(source: str, italian: str) -> bool:
    return len(italian) > 1.6 * len(source) + 8


def check(source: str, italian: str, keep: list[str]) -> list[str]:
    """Restituisce i codici dei problemi di `italian` rispetto a `source`; lista vuota = nessun problema.

    `keep` sono i termini del glossario che devono restare visibili nella traduzione.
    """
    problems = []
    if _check_empty(source, italian):
        problems.append("empty")
    if _check_tokens(source, italian):
        problems.append("tokens")
    if _check_newlines(source, italian):
        problems.append("newlines")
    if _check_cjk(source, italian):
        problems.append("cjk")
    if _check_glossary(source, italian, keep):
        problems.append("glossary")
    if _check_untranslated(source, italian, keep):
        problems.append("untranslated")
    if _check_length(source, italian):
        problems.append("length")
    return problems
