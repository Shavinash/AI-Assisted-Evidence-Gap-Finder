"""Precision filters for entities found by NER. Each takes plain (text, tag) tuples so it can be tested
without loading a language model."""
import re

from . import lexicon

Tok = tuple[str, str]  # (text, spaCy coarse part-of-speech tag)

_BAD_PERSON_POS = {"VERB", "ADJ", "ADV", "NUM", "DET", "ADP", "PRON", "AUX", "CCONJ", "SCONJ"}
_NAME_CHARS = re.compile(r"^[^\W\d_][\w.'’\-]*$", re.UNICODE)

ADDRESS_RE = re.compile(
    r"(?:\b\d+[A-Za-z]?,?\s+)?(?:[A-Z][\w'’\-]*\s+){1,3}"
    r"(?:Street|St|Road|Rd|Avenue|Ave|Lane|Nagar|Colony|Market|Station|Park|Hospital|School|College|"
    r"Bridge|Junction|Circle|Chowk|Highway|Mall|Temple|Airport|Square|Plaza|Complex)\b"
)


def person_ok(tokens: list[Tok]) -> bool:
    """True only if the entity looks like a real person's name."""
    if not 1 <= len(tokens) <= 4:
        return False
    text = " ".join(t for t, _ in tokens)
    low = text.lower()
    if low in lexicon.TOPIC_TERMS or low in lexicon.NON_PERSON_WORDS:
        return False
    if any(ch.isdigit() for ch in text) or (text.isupper() and len(text) <= 3):
        return False
    propn = nouns = 0
    for i, (word, pos) in enumerate(tokens):
        if not _NAME_CHARS.match(word):
            return False
        if i > 0 and i < len(tokens) - 1 and word.lower() in lexicon.NAME_PARTICLES:
            continue  # "al", "van", "bin" between name parts
        if word[0].islower():
            return False  # "Tacos al pastor": a lower-case word that is not a name particle
        if pos in _BAD_PERSON_POS:
            return False
        if word.lower() in lexicon.NON_PERSON_WORDS and len(tokens) == 1:
            return False
        if pos == "PROPN" or pos == "X":
            propn += 1
        elif pos == "NOUN":
            nouns += 1
    return propn >= 1 and nouns <= propn


def location_ok(label: str, tokens: list[Tok]) -> bool:
    """True only if the entity looks like a real place (rejects subjects like 'Artificial Intelligence')."""
    if not 1 <= len(tokens) <= 6:
        return False
    text = " ".join(t for t, _ in tokens)
    if text.lower() in lexicon.TOPIC_TERMS:
        return False
    propn = 0
    has_suffix = any(w.lower().strip(".") in lexicon.LOC_SUFFIXES for w, _ in tokens)
    for i, (word, pos) in enumerate(tokens):
        lw = word.lower().strip(".")
        if any(ch.isdigit() for ch in word):
            if not has_suffix:
                return False  # house numbers are only fine inside an address
            continue
        if lw in lexicon.LOC_CONNECTORS and 0 < i < len(tokens) - 1:
            continue
        if word[0].islower():
            return False
        if pos == "ADJ" and lw not in lexicon.LOC_ADJECTIVES:
            return False  # "Artificial" in "Artificial Intelligence"
        if pos in ("VERB", "ADV", "AUX", "PRON", "DET", "NUM"):
            return False
        if pos == "PROPN":
            propn += 1
    return propn >= 1 or has_suffix and propn + sum(1 for w, _ in tokens if w[0].isupper()) >= 2


def find_addresses(text: str) -> list[str]:
    """Find street / landmark style places ('Main Street', 'Gandhi Nagar') by pattern."""
    found = []
    for m in ADDRESS_RE.finditer(text):
        words = m.group(0).split()
        while words and words[0].lower().strip(",") in lexicon.LEADING_STOPWORDS:
            words = words[1:]
        if len(words) >= 2:
            found.append(" ".join(words))
    return found


def object_phrase(tokens: list[tuple[str, str, str, str]]) -> str | None:
    """Return a short phrase for a physical object, or None.

    `tokens` are (text, lemma, pos, dep) for one noun chunk. The head noun must be in the physical-object
    lexicon, so abstract nouns ('report', 'decision') and people are never returned.
    """
    head = None
    for text, lemma, pos, dep in reversed(tokens):
        if pos == "NOUN":
            head = (text, lemma.lower())
            break
    if head is None or head[1] not in lexicon.PHYSICAL_OBJECTS:
        return None
    words = []
    for text, lemma, pos, dep in tokens:
        if pos in ("DET", "PRON", "NUM", "PUNCT") or dep in ("poss", "case"):
            continue
        words.append(text.lower())
    phrase = " ".join(words).strip()
    return phrase if 0 < len(phrase) <= 40 else None
