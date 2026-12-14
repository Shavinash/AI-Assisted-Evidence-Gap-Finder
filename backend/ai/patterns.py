"""Regular-expression helpers for dates and clock times, with validation (no third-party imports)."""
import re
from datetime import date

_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
          r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?")
_ORD = r"(?:st|nd|rd|th)?"
_MONTH_NUM = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
_MONTH_WORDS = {"january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december"}
_RELATIVE = {"yesterday", "today", "tomorrow", "tonight", "weekend"}
_PART_OF_DAY = {"morning", "afternoon", "evening", "night", "noon", "midnight", "dawn", "dusk", "tonight"}

DATE_RE = re.compile(
    r"(?<![\w/\-.:])(?:"
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}"
    rf"|\d{{1,2}}{_ORD}\s+(?:of\s+)?{_MONTH}(?:,?\s+\d{{4}})?"
    rf"|{_MONTH}\s+\d{{1,2}}{_ORD}(?:,?\s+\d{{4}})?"
    rf"|{_MONTH}\s+\d{{4}}"
    r")(?![\w/\-])",
    re.IGNORECASE,
)

_AMPM = r"(?:[ap]\.m\.|[ap]m)"  # "p.m." keeps its dots, but "PM." does not swallow the sentence's full stop
TIME_RE = re.compile(
    rf"(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s?{_AMPM}(?!\w))?(?![\d:])"
    rf"|(?<![\d:.])(?:1[0-2]|0?[1-9])\s?{_AMPM}(?!\w)"
    r"|(?<!\d)(?:[01]\d|2[0-3])[0-5]\d\s?(?:hrs|hours)\b",
    re.IGNORECASE,
)

# A number that follows one of these words is an identifier (student ID, phone, ticket...), not a date or time.
_ID_WORDS = (r"id|i\.d\.|roll|reg|registration|enrol(?:l)?ment|student|usn|uid|ref|reference|serial|ticket|"
             r"invoice|account|a/c|acct|phone|mobile|tel|contact|aadhaar|aadhar|pan|passport|licen[cs]e|"
             r"plate|fir|number|num|no\.")
ID_CONTEXT_RE = re.compile(
    rf"(?:\b(?:{_ID_WORDS})(?=[\s.:#\-]|$)|#)[\s.:#\-]*(?:(?:no\.?|number|num)\b[\s.:#\-]*)?$",
    re.IGNORECASE,
)


def is_identifier_context(left: str) -> bool:
    """True if the text just before a number marks it as an ID, e.g. 'Student ID: '."""
    return bool(ID_CONTEXT_RE.search(left[-40:]))


def _ok_ymd(y: int, m: int, d: int) -> bool:
    if not 1900 <= y <= 2100:
        return False
    try:
        date(y, m, d)
    except ValueError:
        return False
    return True


def valid_date(value: str) -> bool:
    """Check that a matched date is a real calendar date (rejects 31/02/2024, 13/13/2020, ...)."""
    v = value.strip().rstrip(".")
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", v):
        y, mo, d = map(int, m.groups())
        return _ok_ymd(y, mo, d)
    if m := re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", v):
        a, b, y = map(int, m.groups())
        return _ok_ymd(y, b, a) or _ok_ymd(y, a, b)
    if m := re.fullmatch(rf"(\d{{1,2}}){_ORD}\s+(?:of\s+)?({_MONTH})(?:,?\s+(\d{{4}}))?", v, re.IGNORECASE):
        d, month, y = int(m.group(1)), m.group(2), m.group(3)
        return _ok_ymd(int(y) if y else 2000, _MONTH_NUM[month[:3].lower()], d)
    if m := re.fullmatch(rf"({_MONTH})\s+(\d{{1,2}}){_ORD}(?:,?\s+(\d{{4}}))?", v, re.IGNORECASE):
        month, d, y = m.group(1), int(m.group(2)), m.group(3)
        return _ok_ymd(int(y) if y else 2000, _MONTH_NUM[month[:3].lower()], d)
    if m := re.fullmatch(rf"({_MONTH})\s+(\d{{4}})", v, re.IGNORECASE):
        return 1900 <= int(m.group(2)) <= 2100
    return False


def valid_time(value: str) -> bool:
    s = value.lower().replace(" ", "").replace(".", "")
    if m := re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?(am|pm)?", s):
        h, mi, sec, ampm = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
        if mi > 59 or (sec is not None and int(sec) > 59):
            return False
        return 1 <= h <= 12 if ampm else 0 <= h <= 23
    if m := re.fullmatch(r"(\d{1,2})(am|pm)", s):
        return 1 <= int(m.group(1)) <= 12
    if m := re.fullmatch(r"(\d{2})(\d{2})(?:hrs|hours)", s):
        return int(m.group(1)) <= 23 and int(m.group(2)) <= 59
    return False


def _find(regex: re.Pattern, check, text: str, before: str) -> list[tuple[str, int, int]]:
    found = []
    for m in regex.finditer(text):
        value = m.group(0).strip()
        left = before + text[:m.start()]
        if is_identifier_context(left) or not check(value):
            continue
        found.append((value, m.start(), m.end()))
    return found


def find_dates(text: str, before: str = "") -> list[tuple[str, int, int]]:
    """Return (value, start, end) for each real calendar date. `before` is text preceding `text`."""
    return _find(DATE_RE, valid_date, text, before)


def find_times(text: str, before: str = "") -> list[tuple[str, int, int]]:
    """Return (value, start, end) for each valid clock time. `before` is text preceding `text`."""
    return _find(TIME_RE, valid_time, text, before)


def overlaps(a: int, b: int, spans: list[tuple[str, int, int]]) -> bool:
    return any(a < end and start < b for _, start, end in spans)


def _words_of(text: str) -> list[str]:
    return [w.strip(".,;:()") for w in text.split() if w.strip(".,;:()")]


def date_entity_ok(text: str, left: str = "") -> bool:
    """Decide whether a spaCy DATE entity is a real date reference (not an ID, code or duration)."""
    t = text.strip()
    if not t or is_identifier_context(left):
        return False
    words = _words_of(t)
    for w in words:  # alphanumeric codes such as 2021CS045 are identifiers
        if any(c.isalpha() for c in w) and any(c.isdigit() for c in w) and not re.fullmatch(r"\d{1,2}(st|nd|rd|th)", w, re.I):
            return False
    for w in words:
        lw = w.lower()
        if lw in _WEEKDAYS or lw in _RELATIVE:
            return True
        if lw in _MONTH_WORDS and (lw != "may" or w[0].isupper() or any(c.isdigit() for c in t)):
            return True
    if find_dates(t, left) and find_dates(t, left)[0][0] == t:
        return True
    return bool(re.fullmatch(r"(?:in\s+|year\s+|the\s+year\s+)?(?:19|20)\d{2}", t, re.I)
                and 1900 <= int(re.search(r"\d{4}", t).group(0)) <= 2100)


def time_entity_ok(text: str, left: str = "") -> bool:
    """Decide whether a spaCy TIME entity is a clock time or part of the day (durations are not)."""
    t = text.strip()
    if not t or is_identifier_context(left):
        return False
    if any(w.lower() in _PART_OF_DAY for w in _words_of(t)):
        return True
    found = find_times(t, left)
    return bool(found) and found[0][0] == t
