"""Extract concise events and witness claims from a parsed sentence.

Works on spaCy-style tokens (i, text, lemma_, pos_, dep_, head, children, subtree), so it can be tested
with hand-built parses. Instead of returning a whole sentence, it returns the smallest clause that carries
the claim: who did what, to what, where and when.
"""
import re

REPORTING = frozenset({
    "say", "state", "tell", "claim", "testify", "report", "allege", "assert", "declare", "mention",
    "explain", "describe", "admit", "deny", "confirm", "insist", "add", "reply", "complain", "swear",
    "recall", "remember", "believe",
})
PERCEPTION = frozenset({"see", "hear", "notice", "observe", "witness", "watch", "spot"})
EVENT_VERBS = frozenset({
    "occur", "happen", "arrive", "leave", "enter", "exit", "flee", "run", "shoot", "stab", "hit", "strike",
    "attack", "assault", "steal", "rob", "break", "damage", "scream", "shout", "fall", "crash", "collide",
    "drive", "park", "open", "close", "lock", "unlock", "follow", "argue", "fight", "threaten", "injure",
    "kill", "die", "discover", "push", "grab", "drop", "throw", "fire", "burn", "chase", "escape", "return",
    "depart", "call", "walk", "carry", "pull", "kick", "punch", "slap",
})

SUBJECT_DEPS = ("nsubj", "nsubjpass", "csubj")
_CLAUSE_DEPS = {"dobj", "dative", "attr", "acomp", "oprd", "prep", "agent", "neg", "aux", "auxpass", "prt",
                "advmod", "npadvmod", "xcomp"}
_SKIP = {"relcl", "advcl", "ccomp", "acl", "parataxis", "punct"}
MAX_CLAUSE_TOKENS = 24
MAX_CONTENT_TOKENS = 30
MAX_CLAIM_CHARS = 300
QUOTE_RE = re.compile(r'["“]([^"”]{8,300})["”]')
FIRST_PERSON = {"i", "we"}


def _collect(tok) -> list:
    out = [tok]
    for child in tok.children:
        if child.dep_ not in _SKIP:
            out.extend(_collect(child))
    return out


def render(tokens) -> str:
    text = " ".join(t.text for t in sorted(set(tokens), key=lambda t: t.i))
    text = re.sub(r"\s+([,.;:!?%)])", r"\1", text)
    text = re.sub(r"([(\$₹])\s+", r"\1", text)
    text = re.sub(r"\s+(['’]s|n['’]t)\b", r"\1", text)
    text = re.sub(r"(\w)\s-\s(\w)", r"\1-\2", text)
    return text.strip()


def subject_tokens(verb) -> list:
    """The subject roots of a verb, borrowed from the governing verb when it has none of its own."""
    subs = [c for c in verb.children if c.dep_ in SUBJECT_DEPS]
    if subs:
        return subs
    head = verb.head
    if head is verb:
        return []
    if verb.dep_ == "conj":  # "He opened the door and left": 'left' shares the subject of 'opened'
        return [c for c in head.children if c.dep_ in SUBJECT_DEPS]
    if verb.dep_ == "xcomp":  # "I saw a man leave" / "He tried to leave"
        if head.lemma_.lower() in PERCEPTION:
            return [c for c in head.children if c.dep_ == "dobj"]
        return [c for c in head.children if c.dep_ in SUBJECT_DEPS]
    return []


def clause_tokens(verb) -> set:
    """Verb + subject + objects + place/time phrases, without relative or subordinate clauses."""
    pieces = [("subj", _collect(s)) for s in subject_tokens(verb)]
    for child in verb.children:
        if child.dep_ in _CLAUSE_DEPS:
            pieces.append((child.dep_, _collect(child)))
    while 1 + sum(len(p) for _, p in pieces) > MAX_CLAUSE_TOKENS:
        idx = next((i for i in range(len(pieces) - 1, -1, -1) if pieces[i][0] == "prep"), None)
        if idx is None:
            break
        pieces.pop(idx)
    toks = {verb}
    for _, piece in pieces:
        toks.update(piece)
    return toks


def _content_tokens(comp) -> set:
    toks = [t for t in comp.subtree if t.dep_ != "punct"]
    while toks and toks[0].dep_ == "mark":
        toks = toks[1:]
    if len(toks) > MAX_CONTENT_TOKENS:
        return clause_tokens(comp)
    return set(toks)


def _first_child(tok, deps):
    return next((c for c in tok.children if c.dep_ in deps), None)


def _norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def extract_statements(tokens: list, sentence: str, anchors: set) -> list[dict]:
    """Witness claims: reported speech, things seen or heard, direct quotes and first-person assertions."""
    found = []
    for tok in tokens:
        if tok.pos_ not in ("VERB", "AUX"):
            continue
        lemma = tok.lemma_.lower()
        speaker = None
        subj = _first_child(tok, SUBJECT_DEPS)
        if subj is not None:
            speaker = render(_collect(subj))

        if lemma in REPORTING:
            comp = _first_child(tok, ("ccomp", "xcomp"))
            if comp is None and tok.dep_ == "parataxis" and tok.head is not tok:
                comp = tok.head  # "He left at nine, she said."
            if comp is not None:
                found.append({"kind": "reported", "speaker": speaker, "tokens": _content_tokens(comp)})
        elif lemma in PERCEPTION:
            comp = _first_child(tok, ("ccomp",))
            obj = _first_child(tok, ("dobj",))
            xcomp = _first_child(tok, ("xcomp",))
            if comp is not None:
                toks = _content_tokens(comp)
            elif obj is not None and xcomp is not None:
                toks = set(_collect(obj)) | _content_tokens(xcomp)
            elif obj is not None:
                toks = clause_tokens(tok)
            else:
                continue
            found.append({"kind": "perceived", "speaker": speaker, "tokens": toks})
        elif tok.dep_ in ("ROOT", "conj") and any(
                c.dep_ == "nsubj" and c.lower_ in FIRST_PERSON for c in subject_tokens(tok)):
            toks = clause_tokens(tok)
            if {t.i for t in toks} & anchors:  # only first-person statements that pin down a time, place, person or thing
                found.append({"kind": "first_person", "speaker": speaker, "tokens": toks})

    claims = []
    for f in found:
        if len(f["tokens"]) < 3:
            continue
        text = render(f["tokens"])[:MAX_CLAIM_CHARS]
        claims.append({**f, "text": text, "norm": _norm(text)})

    # An inner claim contained in a larger one ("she saw X" inside "the witness said she saw X") is redundant.
    kept = []
    for c in claims:
        if any(o is not c and c["tokens"] < o["tokens"] for o in claims):
            continue
        if any(o["norm"] == c["norm"] for o in kept):
            continue
        kept.append(c)

    for m in QUOTE_RE.finditer(sentence):
        quote = m.group(1).strip().rstrip(".!?").strip()
        q = _norm(quote)
        if len(q.split()) >= 3 and not any(q in c["norm"] or c["norm"] in q for c in kept):
            kept.append({"kind": "quoted", "speaker": None, "tokens": frozenset(), "text": quote[:MAX_CLAIM_CHARS],
                         "norm": q})
    return kept


def extract_events(tokens: list) -> list[dict]:
    """Concise events: an actor doing something, with the object, place and time that the sentence gives."""
    events, seen = [], set()
    for tok in tokens:
        if tok.pos_ != "VERB" or tok.lemma_.lower() not in EVENT_VERBS:
            continue
        if tok.dep_ in ("amod", "acl", "relcl") and not tok.children:
            continue
        if tok.lemma_.lower() in REPORTING or tok.lemma_.lower() in PERCEPTION:
            continue
        has_actor = bool(subject_tokens(tok))
        has_object = any(c.dep_ == "dobj" for c in tok.children)
        toks = clause_tokens(tok)
        if len(toks) < 3 or not (has_actor or has_object):
            continue
        text = render(toks)[:MAX_CLAIM_CHARS]
        if _norm(text) in seen:
            continue
        seen.add(_norm(text))
        events.append({"kind": "event", "text": text, "tokens": frozenset(t.i for t in toks)})
    return events
