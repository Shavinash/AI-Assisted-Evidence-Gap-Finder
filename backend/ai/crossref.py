"""Phase 6: case-level cross-referencing (pure logic, no database and no model).

Facts extracted from every processed evidence file of a case are grouped into statement units, suitable
cross-source pairs are built, and `plan_sync` decides how stored results must change when the evidence changes.
Image observations are never paired: they describe how a photograph appears, they do not make claims.
"""
import hashlib
import re

MAX_PAIRS = 400
MIN_WORDS = 4
ENTITY_TYPES = ("date", "time", "location", "person")
CATEGORY_ORDER = ("date", "time", "location", "person")
_STOP = frozenset("""a an the and or but if of at in on by to from for with without into over under about as is was were be been
being are am do did does done has have had having it its this that these those there their they them he him his she her
hers we us our you your i me my not no nor so than then too very can could would should shall will may might must also
just said say says told tell stated claimed reported""".split())
_WORD = re.compile(r"[a-z0-9]+")


def norm(text: str) -> str:
    return " ".join(str(text).lower().split()).strip(" .!?;:")


def content_tokens(text: str) -> frozenset:
    return frozenset(w for w in _WORD.findall(norm(text)) if len(w) >= 3 and w not in _STOP)


def unit_key(evidence_id: str, statement: str) -> str:
    return f"{evidence_id}|{norm(statement)}"


def pair_key(unit_a: dict, unit_b: dict) -> str:
    """Order-independent, stable key: the same two statements always give the same key."""
    left, right = sorted((unit_key(unit_a["evidence_id"], unit_a["statement"]),
                          unit_key(unit_b["evidence_id"], unit_b["statement"])))
    return hashlib.sha1(f"{left}\n{right}".encode("utf-8")).hexdigest()


def build_units(facts: list[dict]) -> list[dict]:
    """Group fact rows into one unit per (evidence file, source sentence).

    A fact row needs: evidence_id, fact_type, value, statement, source_ref, is_visual_observation.
    Visual observations and facts without a source sentence are ignored.
    """
    units: dict[str, dict] = {}
    for f in facts:
        if f.get("is_visual_observation") or not f.get("statement"):
            continue
        key = unit_key(f["evidence_id"], f["statement"])
        unit = units.get(key)
        if unit is None:
            unit = units[key] = {"evidence_id": f["evidence_id"], "statement": " ".join(f["statement"].split()),
                                 "source_ref": f["source_ref"], "entities": {t: set() for t in ENTITY_TYPES},
                                 "kinds": set()}
        unit["kinds"].add(f["fact_type"])
        if f["fact_type"] in unit["entities"]:
            unit["entities"][f["fact_type"]].add(norm(f["value"]))
    out = []
    for unit in units.values():
        if len(unit["statement"].split()) < MIN_WORDS:
            continue
        unit["tokens"] = content_tokens(unit["statement"])
        if unit["tokens"]:
            out.append(unit)
    out.sort(key=lambda u: (u["evidence_id"], u["statement"]))
    return out


def _relevance(a: dict, b: dict) -> float:
    """0 means the two statements are not about the same thing and must not be compared."""
    shared_tokens = a["tokens"] & b["tokens"]
    shared_people = a["entities"]["person"] & b["entities"]["person"]
    shared_places = a["entities"]["location"] & b["entities"]["location"]
    union = len(a["tokens"] | b["tokens"]) or 1
    jaccard = len(shared_tokens) / union
    comparable_type = any(a["entities"][t] and b["entities"][t] for t in ENTITY_TYPES)
    related = bool(shared_people or shared_places or len(shared_tokens) >= 2 or jaccard >= 0.3
                   or (comparable_type and shared_tokens))
    if not related:
        return 0.0
    return 3.0 * len(shared_people) + 3.0 * len(shared_places) + 4.0 * jaccard + len(shared_tokens)


def category_of(a: dict, b: dict) -> str:
    for t in CATEGORY_ORDER:
        if a["entities"][t] and b["entities"][t]:
            return t
    return "statement"


def candidate_pairs(units: list[dict], max_pairs: int = MAX_PAIRS) -> list[dict]:
    """Cross-source pairs worth classifying, most relevant first. Same-file pairs are never built."""
    found = []
    for i, a in enumerate(units):
        for b in units[i + 1:]:
            if a["evidence_id"] == b["evidence_id"] or norm(a["statement"]) == norm(b["statement"]):
                continue
            score = _relevance(a, b)
            if score > 0:
                found.append({"key": pair_key(a, b), "a": a, "b": b, "score": score, "category": category_of(a, b)})
    found.sort(key=lambda p: (-p["score"], p["key"]))
    return found[:max_pairs]


def plan_sync(existing: list[dict], pairs: list[dict], model_version_id: str | None) -> dict:
    """Decide how stored results change after (re-)analysis.

    existing: rows with id, pair_key, review_status, is_stale, model_version_id (legacy rows may lack a key).
    Returns the pair keys to classify and insert, rows to refresh, stale rows to delete, reviewed rows to flag
    stale (never deleted), and rows to bring back from stale. Reviewer decisions are never discarded.
    """
    current = {p["key"]: p for p in pairs}
    by_key: dict[str, list[dict]] = {}
    for row in existing:
        if row.get("pair_key"):
            by_key.setdefault(row["pair_key"], []).append(row)

    plan = {"insert": [], "reclassify": [], "delete": [], "mark_stale": [], "unstale": [], "keep": [],
            "duplicates_removed": []}
    for key in current:
        rows = by_key.get(key)
        if not rows:
            plan["insert"].append(key)
            continue
        rows.sort(key=lambda r: (r["review_status"] == "pending", r.get("id", "")))  # reviewed row first
        keeper, extras = rows[0], rows[1:]
        plan["duplicates_removed"] += [r["id"] for r in extras if r["review_status"] == "pending"]
        if keeper.get("is_stale"):
            plan["unstale"].append(keeper["id"])
        if keeper["review_status"] == "pending" and keeper.get("model_version_id") != model_version_id:
            plan["reclassify"].append(keeper["id"])
        else:
            plan["keep"].append(keeper["id"])
    for key, rows in by_key.items():
        if key in current:
            continue
        for row in rows:
            if row["review_status"] == "pending":
                plan["delete"].append(row["id"])
            elif not row.get("is_stale"):
                plan["mark_stale"].append(row["id"])
    return plan


def explanation(label: str, score: float) -> str:
    """Describe the real model output; nothing here is a judgement about which statement is true."""
    return (f"The active model labelled this pair '{label}' with a softmax score of {score:.2f}. The score is a "
            "model output, not a calibrated probability, and the model compares wording only. It does not decide "
            "which statement is true; a reviewer must check both sources.")
