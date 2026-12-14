"""Turn text units into structured facts, each tied to the sentence and source it came from."""
from . import claims, patterns, validators

PERSON_LABELS = {"PERSON"}
PLACE_LABELS = {"GPE", "LOC", "FAC"}
MAX_CHUNK = 90_000  # characters per spaCy call
OBJECT_PREPS = {"with", "using", "by"}
CONTEXT_CHARS = 40  # text before a sentence, used to recognise "Student ID: ..." labels


def _chunks(text: str):
    if len(text) <= MAX_CHUNK:
        yield text
        return
    buf = ""
    for para in text.split("\n"):
        if len(buf) + len(para) + 1 > MAX_CHUNK and buf:
            yield buf
            buf = ""
        buf += para + "\n"
    if buf.strip():
        yield buf


def _drop_contained(values: list[str]) -> list[str]:
    """Remove 'Ravi' when 'Ravi Kumar' is also present in the same sentence."""
    unique = list(dict.fromkeys(v for v in values if v))
    return [v for v in unique
            if not any(v != o and f" {v.lower()} " in f" {o.lower()} " for o in unique)]


def _token_indexes(tokens, sent_start: int, spans) -> set[int]:
    out = set()
    for _, a, b in spans:
        for t in tokens:
            start = t.idx - sent_start
            if start < b and start + len(t.text) > a:
                out.add(t.i)
    return out


def extract_facts(units: list[dict], nlp) -> list[dict]:
    """Return fact dicts: fact_type, value, statement (source sentence), source_ref.

    Types: person, date, time, location, object, event, statement.
    Events and statements are concise claims, not whole sentences.
    """
    facts: list[dict] = []
    seen: set[tuple] = set()

    def add(kind: str, value: str, sentence: str, ref: str) -> None:
        value = " ".join(value.split())
        if not value:
            return
        key = (kind, value.lower(), sentence, ref)
        if key in seen:
            return
        seen.add(key)
        facts.append({"fact_type": kind, "value": value, "statement": sentence, "source_ref": ref})

    for unit in units:
        ref = unit["ref"]
        for chunk in _chunks(unit["text"]):
            doc = nlp(chunk)
            for sent in doc.sents:
                tokens = [t for t in sent if not t.is_space]
                if len(sent.text.strip()) < 8 or len([t for t in tokens if not t.is_punct]) < 3:
                    continue
                sentence = " ".join(sent.text.split())[:600]
                before = chunk[max(0, sent.start_char - CONTEXT_CHARS):sent.start_char]
                anchors: set[int] = set()

                rx_dates = patterns.find_dates(sent.text, before)
                rx_times = patterns.find_times(sent.text, before)
                rx_spans = rx_dates + rx_times
                for value, _, _ in rx_dates:
                    add("date", value, sentence, ref)
                for value, _, _ in rx_times:
                    add("time", value, sentence, ref)
                anchors |= _token_indexes(tokens, sent.start_char, rx_spans)

                people, places = [], []
                for ent in sent.ents:
                    a, b = ent.start_char - sent.start_char, ent.end_char - sent.start_char
                    left = before + sent.text[:a]
                    ent_tokens = [(t.text, t.pos_) for t in ent]
                    if ent.label_ in PERSON_LABELS:
                        if validators.person_ok(ent_tokens):
                            people.append(" ".join(ent.text.split()))
                            anchors.update(t.i for t in ent)
                    elif ent.label_ in PLACE_LABELS:
                        if validators.location_ok(ent.label_, ent_tokens):
                            places.append(" ".join(ent.text.split()))
                            anchors.update(t.i for t in ent)
                    elif ent.label_ == "DATE" and not patterns.overlaps(a, b, rx_spans):
                        if patterns.date_entity_ok(ent.text, left):
                            add("date", ent.text, sentence, ref)
                            anchors.update(t.i for t in ent)
                    elif ent.label_ == "TIME" and not patterns.overlaps(a, b, rx_spans):
                        if patterns.time_entity_ok(ent.text, left):
                            add("time", ent.text, sentence, ref)
                            anchors.update(t.i for t in ent)
                places.extend(validators.find_addresses(sent.text))
                for person in _drop_contained(people):
                    add("person", person, sentence, ref)
                for place in _drop_contained(places):
                    add("location", place, sentence, ref)

                ent_spans = [(e.start, e.end) for e in sent.ents]
                for nc in sent.noun_chunks:
                    root = nc.root
                    if any(nc.start < e_end and e_start < nc.end for e_start, e_end in ent_spans):
                        continue
                    is_direct = root.dep_ == "dobj"
                    is_tool = root.dep_ == "pobj" and root.head.lower_ in OBJECT_PREPS
                    if not (is_direct or is_tool):
                        continue
                    phrase = validators.object_phrase(
                        [(t.text, t.lemma_, t.pos_, t.dep_) for t in nc])
                    if phrase:
                        add("object", phrase, sentence, ref)
                        anchors.update(t.i for t in nc)

                for event in claims.extract_events(tokens):
                    add("event", event["text"], sentence, ref)
                for claim in claims.extract_statements(tokens, sent.text, anchors):
                    add("statement", claim["text"], sentence, ref)
    return facts
