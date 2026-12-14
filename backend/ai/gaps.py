"""Phase 7: missing-information and logical-gap detection (pure logic, no database and no model).

These are rule-based checks over the facts already extracted from the evidence, not predictions of a neural
network. Each finding says what was checked and is phrased as a question for a human reviewer.
"""
import hashlib
import re
from datetime import date

from .crossref import build_units, norm

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_DMY_NAME = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})\.?,?\s*(\d{4})?", re.I)
_MDY_NAME = re.compile(r"([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?", re.I)
_NUM = re.compile(r"(\d{1,4})[/.-](\d{1,2})[/.-](\d{1,4})")
_TIME = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?m\.?|(\d{1,2}):(\d{2})", re.I)
_VAGUE_ACTOR = re.compile(r"\b(someone|somebody|a man|a woman|a person|an unknown|unknown (?:man|woman|person)|"
                          r"a stranger|two men|two women|some people|a group of (?:men|people))\b", re.I)
_REPORTED = re.compile(r"^(?P<who>[A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*)?)\s+(?:said|told|stated|claimed|reported|"
                       r"mentioned|heard)\b", re.I)
LOCATION_WINDOW_MINUTES = 60


def parse_date(text: str):
    """Return (year|None, month, day) or None when the text is not an unambiguous date."""
    t = " ".join(str(text).split())
    m = _DMY_NAME.search(t)
    if m and m.group(2)[:3].lower() in MONTHS:
        return _checked(int(m.group(3)) if m.group(3) else None, MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
    m = _MDY_NAME.search(t)
    if m and m.group(1)[:3].lower() in MONTHS:
        return _checked(int(m.group(3)) if m.group(3) else None, MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
    m = _NUM.search(t)
    if m:
        a, b, c = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if len(m.group(1)) == 4:
            return _checked(a, b, c)  # year-month-day
        year = c + 2000 if c < 100 else c
        return _checked(year, b, a)  # day-month-year
    return None


def _checked(year, month, day):
    try:
        date(year or 2000, month, day)
    except ValueError:
        return None
    return (year, month, day)


def parse_time(text: str):
    """Minutes since midnight, or None."""
    m = _TIME.search(str(text))
    if not m:
        return None
    if m.group(3):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if not 1 <= hour <= 12 or minute > 59:
            return None
        hour = hour % 12 + (12 if m.group(3).lower() == "p" else 0)
    else:
        hour, minute = int(m.group(4)), int(m.group(5))
        if hour > 23 or minute > 59:
            return None
    return hour * 60 + minute


def same_date(a, b) -> bool:
    if a is None or b is None:
        return False
    return a[1:] == b[1:] and (a[0] is None or b[0] is None or a[0] == b[0])


def _key(*parts) -> str:
    return hashlib.sha1("\n".join(norm(p) for p in parts).encode("utf-8")).hexdigest()


def _missing(category, explanation, source_ref, question, key_parts) -> dict:
    return {"category": category, "explanation": explanation, "source_ref": source_ref,
            "suggested_question": question, "item_key": _key(category, *key_parts)}


def find_missing_information(facts: list[dict], evidence: list[dict], incident_date: date | None,
                             today: date | None = None) -> list[dict]:
    """evidence: dicts with id, filename, category, status. facts as for crossref.build_units."""
    out = []
    names = {e["id"]: e["filename"] for e in evidence}
    textual = [f for f in facts if not f.get("is_visual_observation")]
    units = build_units(textual)
    by_type: dict[str, list[dict]] = {}
    for f in textual:
        by_type.setdefault(f["fact_type"], []).append(f)

    for e in evidence:
        if e["status"] == "failed":
            out.append(_missing("evidence_not_analysed",
                                f"{e['filename']} could not be processed, so nothing from it is part of this analysis.",
                                e["filename"], f"Can a readable copy of {e['filename']} be obtained?", [e["id"]]))
        elif e["status"] == "uploaded":
            out.append(_missing("evidence_not_analysed",
                                f"{e['filename']} has been uploaded but not processed yet.",
                                e["filename"], f"Should {e['filename']} be processed before relying on this analysis?",
                                [e["id"]]))
        elif e["status"] == "processed" and e["category"] == "audio" and not any(
                f["evidence_id"] == e["id"] for f in textual):
            out.append(_missing("audio_without_content",
                                f"No facts were extracted from {e['filename']}; the recording may be silent, unclear "
                                "or in an unsupported language.",
                                e["filename"], f"Is there a clearer recording or a written account for {e['filename']}?",
                                [e["id"]]))

    if not units:
        return out
    case_questions = (
        ("date", "no_dates", "No date is stated anywhere in the processed evidence.",
         "On what date did the events described take place?"),
        ("time", "no_times", "No time of day is stated anywhere in the processed evidence.",
         "At what time did the events described take place?"),
        ("location", "no_locations", "No place is named anywhere in the processed evidence.",
         "Where did the events described take place?"),
        ("person", "no_people", "No person is named anywhere in the processed evidence.",
         "Who was involved in, or witnessed, the events described?"))
    for ftype, category, text, question in case_questions:
        if not by_type.get(ftype):
            out.append(_missing(category, text, None, question, ["case"]))

    if incident_date is not None:
        parsed = [parse_date(f["value"]) for f in by_type.get("date", [])]
        parsed = [p for p in parsed if p]
        target = (incident_date.year, incident_date.month, incident_date.day)
        if parsed and not any(same_date(p, target) for p in parsed):
            out.append(_missing("incident_date_not_supported",
                                f"The recorded incident date ({incident_date.isoformat()}) does not appear in any date "
                                "found in the evidence.", None,
                                "Is there evidence that confirms the recorded incident date?", [incident_date.isoformat()]))

    for e in evidence:
        mine = [u for u in units if u["evidence_id"] == e["id"]]
        if not mine or e["category"] == "image":
            continue
        has_when = any(u["entities"]["date"] or u["entities"]["time"] for u in mine)
        if not has_when and any(u["kinds"] & {"event", "statement"} for u in mine) and len(units) > len(mine):
            out.append(_missing("events_without_date_or_time",
                                f"{e['filename']} describes events but gives no date or time.", e["filename"],
                                f"When did the events described in {e['filename']} happen?", [e["id"]]))

    vague = 0
    for u in units:
        if _VAGUE_ACTOR.search(u["statement"]) and not u["entities"]["person"] and vague < 10:
            vague += 1
            out.append(_missing("unidentified_person",
                                "A statement refers to a person without identifying them.", u["source_ref"],
                                "Who is the person described in: \"" + u["statement"][:140] + "\"?",
                                [u["evidence_id"], u["statement"]]))
    return out


def _gap(gap_type, description, related, reasoning, key_parts) -> dict:
    return {"gap_type": gap_type, "description": description, "related": related, "reasoning": reasoning,
            "item_key": _key(gap_type, *key_parts)}


def find_logical_gaps(facts: list[dict], today: date | None = None) -> list[dict]:
    today = today or date.today()
    textual = [f for f in facts if not f.get("is_visual_observation")]
    units = build_units(textual)
    out = []

    # 1. The same person is placed in two different places at about the same time.
    placed = []
    for u in units:
        people, places = u["entities"]["person"], u["entities"]["location"]
        dates = [d for d in (parse_date(v) for v in u["entities"]["date"]) if d]
        times = [t for t in (parse_time(v) for v in u["entities"]["time"]) if t is not None]
        if people and len(places) == 1 and dates:
            placed.append((u, people, next(iter(places)), dates[0], times[0] if times else None))
    for i, (ua, pa, la, da, ta) in enumerate(placed):
        for ub, pb, lb, db_, tb in placed[i + 1:]:
            shared = pa & pb
            if not shared or la == lb or la in lb or lb in la or not same_date(da, db_):
                continue
            if ta is not None and tb is not None and abs(ta - tb) > LOCATION_WINDOW_MINUTES:
                continue
            who = sorted(shared)[0].title()
            out.append(_gap(
                "location_conflict",
                f"{who} is placed in '{la}' and in '{lb}' on the same date"
                + (" at about the same time." if ta is not None and tb is not None else "."),
                [{"text": ua["statement"], "source": ua["source_ref"]}, {"text": ub["statement"], "source": ub["source_ref"]}],
                "Rule-based check: the same person, the same date and, where stated, times within "
                f"{LOCATION_WINDOW_MINUTES} minutes appear with two different places. This may be an error, a "
                "different person with the same name, or movement between places; a reviewer must decide.",
                [ua["evidence_id"], ua["statement"], ub["evidence_id"], ub["statement"]]))

    # 2. A date that lies in the future.
    for u in units:
        for v in u["entities"]["date"]:
            d = parse_date(v)
            if d and d[0] is not None and (d[0], d[1], d[2]) > (today.year, today.month, today.day):
                out.append(_gap("future_date", f"The date '{v}' lies in the future.",
                                [{"text": u["statement"], "source": u["source_ref"]}],
                                "Rule-based check: a date later than today cannot describe something that already "
                                "happened. It may be a typing error, an appointment or a plan.",
                                [u["evidence_id"], u["statement"], v]))

    # 3. A claim that depends on a person who gives no account of their own anywhere in the case.
    speakers = {}
    for u in units:
        m = _REPORTED.match(u["statement"])
        if m:
            speakers.setdefault(norm(m.group("who")), []).append(u)
    for who, said in speakers.items():
        if who in {"he", "she", "they", "it", "we", "i", "someone"}:
            continue
        own = any(who in {norm(p) for p in u["entities"]["person"]} and not _REPORTED.match(u["statement"])
                  for u in units)
        files = {u["evidence_id"] for u in said}
        if not own and len(files) == 1:
            u = said[0]
            out.append(_gap("uncorroborated_secondhand",
                            f"A statement is attributed to {who.title()}, who has no account of their own in the evidence.",
                            [{"text": u["statement"], "source": u["source_ref"]}],
                            "Rule-based check: the claim is reported by someone else and no separate evidence from the "
                            "named person was found. It may still be accurate; it is simply not independently supported.",
                            [u["evidence_id"], who]))
    return out
