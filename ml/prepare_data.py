"""Prepare the data for fine-tuning the contradiction classifier.

Run from the project folder:
  python -m ml.prepare_data build-domain                  generate candidate evidence-specific pairs
  python -m ml.prepare_data review-sheet                  export a blind sample for a person to label
  python -m ml.prepare_data apply-review <sheet.csv>      record the reviewer's labels
  python -m ml.prepare_data prepare                       clean, de-duplicate and split SNLI + MultiNLI + domain data
  python -m ml.prepare_data prepare --domain-only         same, without downloading SNLI / MultiNLI (quick tests)

Labels are "contradiction", "consistent" (entailment) and "neutral" (insufficient information).
Domain labels come from templates and are only CANDIDATE labels until a reviewer has checked them; the
`human_verified` column records which ones a person confirmed.
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import domain_data

DATA_DIR = Path(__file__).resolve().parent / "data"
CANDIDATES = DATA_DIR / "domain_candidates.csv"
SHEET = DATA_DIR / "domain_review.csv"
DECISIONS = DATA_DIR / "domain_decisions.csv"
LABELS = domain_data.LABELS
NLI_LABEL_NAMES = {0: "consistent", 1: "neutral", 2: "contradiction"}  # SNLI / MultiNLI label ids
MAX_CHARS = 400
COLUMNS = ["statement_a", "statement_b", "label", "source", "category", "scenario_id", "human_verified",
           "unseen_phrasing"]
DOMAIN_COLUMNS = ["id", "statement_a", "statement_b", "label", "category", "scenario_id", "split", "template_ids",
                  "unseen_phrasing", "label_source", "human_verified"]
BOOL_COLUMNS = ("human_verified", "unseen_phrasing")


# ---------------------------------------------------------------- helpers
def norm(text) -> str:
    return " ".join(str(text).lower().split())


def pair_key(a, b) -> frozenset:
    """Order-independent key for a sentence pair (used to detect leakage between splits)."""
    return frozenset((norm(a), norm(b)))


def _bool(value) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        for col in BOOL_COLUMNS:
            if col in r:
                r[col] = _bool(r[col])
    return rows


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------- cleaning
def clean_rows(rows: list[dict]) -> tuple[list[dict], Counter]:
    """Remove empty, over-long, mislabelled, trivial, duplicate and contradictorily-labelled pairs."""
    report: Counter = Counter()
    kept, seen, conflicts = [], {}, set()
    for r in rows:
        a = " ".join(str(r.get("statement_a") or "").split())
        b = " ".join(str(r.get("statement_b") or "").split())
        label = str(r.get("label") or "").strip().lower()
        if not a or not b:
            report["empty_text"] += 1
        elif len(a) > MAX_CHARS or len(b) > MAX_CHARS:
            report["too_long"] += 1
        elif label not in LABELS:
            report["invalid_label"] += 1
        elif norm(a) == norm(b):
            report["identical_statements"] += 1
        else:
            key = (norm(a), norm(b))
            if key in seen:
                if seen[key] == label:
                    report["duplicate"] += 1
                else:
                    conflicts.add(key)
                continue
            seen[key] = label
            kept.append({**r, "statement_a": a, "statement_b": b, "label": label})
    if conflicts:
        kept = [r for r in kept if (norm(r["statement_a"]), norm(r["statement_b"])) not in conflicts]
        report["pairs_with_conflicting_labels"] = len(conflicts)
    return kept, report


# ---------------------------------------------------------------- leakage control
def drop_leaks(eval_rows: list[dict], reference_rows: list[dict]) -> tuple[list[dict], int]:
    """Remove evaluation rows that also appear in the reference (training) data.

    A row leaks if the same sentence pair occurs in the reference rows, or, for SNLI / MultiNLI rows, if its
    premise does (the same premise must never be seen in training and evaluation).
    """
    ref_pairs = {pair_key(r["statement_a"], r["statement_b"]) for r in reference_rows}
    ref_premises = {norm(r["statement_a"]) for r in reference_rows if r.get("source") != "domain"}
    kept = []
    for r in eval_rows:
        if pair_key(r["statement_a"], r["statement_b"]) in ref_pairs:
            continue
        if r.get("source") != "domain" and norm(r["statement_a"]) in ref_premises:
            continue
        kept.append(r)
    return kept, len(eval_rows) - len(kept)


def verify_no_leakage(splits: dict[str, list[dict]]) -> None:
    train_pairs = {pair_key(r["statement_a"], r["statement_b"]) for r in splits["train"]}
    train_premises = {norm(r["statement_a"]) for r in splits["train"] if r["source"] != "domain"}
    for name in ("val", "test_nli", "test_domain"):
        for r in splits[name]:
            if pair_key(r["statement_a"], r["statement_b"]) in train_pairs:
                raise AssertionError(f"Leak: a sentence pair in '{name}' also appears in the training data.")
            if r["source"] != "domain" and norm(r["statement_a"]) in train_premises:
                raise AssertionError(f"Leak: a premise in '{name}' also appears in the training data.")
    scen: dict[str, set] = defaultdict(set)
    for name, rows in splits.items():
        for r in rows:
            if r["source"] == "domain" and r.get("scenario_id"):
                scen[r["scenario_id"]].add("test" if name.startswith("test") else name)
    bad = [s for s, where in scen.items() if len(where) > 1]
    if bad:
        raise AssertionError(f"Leak: {len(bad)} scenario(s) are spread over more than one split.")


def assemble(nli: dict[str, list[dict]], domain_rows: list[dict], seed: int) -> tuple[dict, dict]:
    """Clean everything, build the splits and remove leaks. Returns (splits, report)."""
    report: dict = {}
    nli_clean = {}
    for part, rows in nli.items():
        nli_clean[part], c = clean_rows(rows)
        report[f"cleaned_nli_{part}"] = dict(c)
    domain, c = clean_rows(domain_rows)
    report["cleaned_domain"] = dict(c)

    by_split: dict[str, list[dict]] = {"train": [], "val": [], "test": []}
    for r in domain:
        by_split[r["split"]].append(r)
    for rows in by_split.values():
        for r in rows:
            r["source"] = "domain"

    train = nli_clean["train"] + by_split["train"]
    val, n_val = drop_leaks(nli_clean["val"] + by_split["val"], train)
    reference = train + val
    test_nli, n_nli = drop_leaks(nli_clean["test"], reference)
    test_domain, n_dom = drop_leaks(by_split["test"], reference)
    report["leaks_removed"] = {"val": n_val, "test_nli": n_nli, "test_domain": n_dom}

    random.Random(seed).shuffle(train)
    splits = {"train": train, "val": val, "test_nli": test_nli, "test_domain": test_domain}
    verify_no_leakage(splits)
    return splits, report


# ---------------------------------------------------------------- domain data and review
def load_decisions() -> dict[str, dict]:
    return {r["id"]: r for r in read_csv(DECISIONS)} if DECISIONS.is_file() else {}


def apply_decisions(rows: list[dict], decisions: dict[str, dict]) -> tuple[list[dict], Counter]:
    """Apply reviewer decisions: confirm, correct or remove candidate rows."""
    stats: Counter = Counter()
    out = []
    for r in rows:
        d = decisions.get(r["id"])
        if d is None:
            out.append(r)
            continue
        if d["reviewer_label"] == "invalid":
            stats["removed_as_invalid"] += 1
            continue
        if d["reviewer_label"] != r["label"]:
            r = {**r, "label": d["reviewer_label"], "label_source": "human"}
            stats["relabelled"] += 1
        else:
            stats["confirmed"] += 1
        out.append({**r, "human_verified": True})
    return out, stats


def load_candidates() -> list[dict]:
    if not CANDIDATES.is_file():
        sys.exit("No candidate data found. Run:  python -m ml.prepare_data build-domain")
    return read_csv(CANDIDATES)


def make_review_sheet(rows: list[dict], per_label: int, seed: int, decided: set[str]) -> list[dict]:
    """A blind sample (the proposed label is hidden) with half of it from the held-out test scenarios."""
    rng = random.Random(seed)
    pool = [r for r in rows if r["id"] not in decided]
    sample = []
    for label in LABELS:
        test = [r for r in pool if r["label"] == label and r["split"] == "test"]
        rest = [r for r in pool if r["label"] == label and r["split"] != "test"]
        k_test = min(len(test), per_label // 2)
        k_rest = min(len(rest), per_label - k_test)
        sample += rng.sample(test, k_test) + rng.sample(rest, k_rest)
    rng.shuffle(sample)
    return [{"id": r["id"], "statement_a": r["statement_a"], "statement_b": r["statement_b"],
             "reviewer_label": "", "notes": ""} for r in sample]


def record_review(sheet_rows: list[dict], candidates: dict[str, dict]) -> tuple[list[dict], Counter, list[str]]:
    """Turn a filled-in sheet into decisions. Returns (decisions, statistics, problems)."""
    stats: Counter = Counter()
    decisions, problems = [], []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for n, r in enumerate(sheet_rows, start=2):
        label = (r.get("reviewer_label") or "").strip().lower()
        if not label:
            continue
        cand = candidates.get(r["id"])
        if cand is None:
            problems.append(f"line {n}: unknown id {r['id']}")
        elif label not in LABELS and label != "invalid":
            problems.append(f"line {n}: '{label}' is not one of contradiction, consistent, neutral, invalid")
        else:
            decisions.append({"id": r["id"], "proposed_label": cand["label"], "reviewer_label": label,
                              "decided_at": now})
            stats["reviewed"] += 1
            stats["agreed" if label == cand["label"] else "disagreed"] += 1
    return decisions, stats, problems


def cmd_build_domain(args) -> None:
    rows = domain_data.build_dataset(args.scenarios, args.seed)
    write_csv(CANDIDATES, rows, DOMAIN_COLUMNS)
    print(f"Wrote {len(rows)} candidate pairs to {CANDIDATES}")
    for split in ("train", "val", "test"):
        c = Counter(r["label"] for r in rows if r["split"] == split)
        print(f"  {split:5} {sum(c.values()):6}  " + "  ".join(f"{k}={c[k]}" for k in LABELS))
    print("These labels come from templates. Export a sample for a person to check with:  "
          "python -m ml.prepare_data review-sheet")


def cmd_review_sheet(args) -> None:
    rows = load_candidates()
    sheet = make_review_sheet(rows, args.per_label, args.seed, set(load_decisions()))
    write_csv(SHEET, sheet, ["id", "statement_a", "statement_b", "reviewer_label", "notes"])
    print(f"Wrote {len(sheet)} pairs to {SHEET}")
    print("For each row, fill 'reviewer_label' with one of:\n"
          "  contradiction  the two statements cannot both be true\n"
          "  consistent     they say the same thing (or one clearly follows from the other)\n"
          "  neutral        one neither supports nor contradicts the other\n"
          "  invalid        unclear, ungrammatical or impossible to judge\n"
          "Judge each pair on its own wording. Then run:  python -m ml.prepare_data apply-review " + str(SHEET))


def cmd_apply_review(args) -> None:
    candidates = {r["id"]: r for r in load_candidates()}
    decisions, stats, problems = record_review(read_csv(Path(args.sheet)), candidates)
    for p in problems:
        print("WARNING", p)
    if not decisions:
        sys.exit("No reviewed rows found. Fill the 'reviewer_label' column first.")
    merged = load_decisions()
    merged.update({d["id"]: d for d in decisions})
    write_csv(DECISIONS, list(merged.values()), ["id", "proposed_label", "reviewer_label", "decided_at"])
    n = stats["reviewed"]
    print(f"Recorded {n} decisions ({len(merged)} in total).")
    print(f"Reviewer agreed with the template label on {stats['agreed']} of {n} "
          f"({100 * stats['agreed'] / n:.1f}%); disagreed on {stats['disagreed']}.")
    pairs = Counter((d["proposed_label"], d["reviewer_label"]) for d in decisions)
    for (proposed, reviewer), count in sorted(pairs.items()):
        if proposed != reviewer:
            print(f"  template said {proposed:13} reviewer said {reviewer:13} x{count}")


# ---------------------------------------------------------------- SNLI / MultiNLI
def load_nli(per_label: int, eval_per_label: int, seed: int) -> dict[str, list[dict]]:
    try:
        from datasets import load_dataset
    except ImportError:
        sys.exit("The 'datasets' package is required. Run: pip install -r requirements.txt")
    try:
        snli = load_dataset("stanfordnlp/snli")
        mnli = load_dataset("nyu-mll/multi_nli")
    except Exception as exc:
        sys.exit(f"Could not download SNLI / MultiNLI ({exc}). Check your internet connection, "
                 "or use --domain-only for a quick test without them.")

    def take(ds, n: int, source: str) -> list[dict]:
        rows = []
        for label_id, label in NLI_LABEL_NAMES.items():
            sub = ds.filter(lambda x, lid=label_id: x["label"] == lid).shuffle(seed=seed)
            sub = sub.select(range(min(n, len(sub))))
            rows += [{"statement_a": e["premise"], "statement_b": e["hypothesis"], "label": label,
                      "source": source, "category": "nli", "scenario_id": "", "human_verified": False,
                      "unseen_phrasing": False} for e in sub]
        return rows

    return {
        "train": take(snli["train"], per_label, "snli") + take(mnli["train"], per_label, "mnli"),
        "val": take(snli["validation"], eval_per_label, "snli") + take(mnli["validation_mismatched"], eval_per_label, "mnli"),
        "test": take(snli["test"], eval_per_label, "snli") + take(mnli["validation_matched"], eval_per_label, "mnli"),
    }


def _summarise(rows: list[dict]) -> dict:
    return {"n": len(rows), "by_label": dict(Counter(r["label"] for r in rows)),
            "by_source": dict(Counter(r["source"] for r in rows)),
            "human_verified": sum(1 for r in rows if r.get("human_verified")),
            "unseen_phrasing": sum(1 for r in rows if r.get("unseen_phrasing"))}


def cmd_prepare(args) -> None:
    domain = load_candidates()
    decisions = load_decisions()
    domain, decision_stats = apply_decisions(domain, decisions)
    nli = {"train": [], "val": [], "test": []} if args.domain_only else load_nli(
        args.nli_per_label, args.nli_eval_per_label, args.seed)
    splits, report = assemble(nli, domain, args.seed)

    out = Path(args.out_dir)
    for name, rows in splits.items():
        write_csv(out / f"{name}.csv", rows, COLUMNS)
    summary = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": args.seed, "domain_only": args.domain_only,
        "nli_per_label_per_source": None if args.domain_only else args.nli_per_label,
        "reviewer_decisions_applied": dict(decision_stats),
        "cleaning": report,
        "splits": {name: _summarise(rows) for name, rows in splits.items()},
        "note": ("Domain labels are template-generated; only rows with human_verified=true were checked by a "
                 "person. Domain test pairs never share a scenario or an exact pair with training data."),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Wrote {out}/train.csv, val.csv, test_nli.csv, test_domain.csv and summary.json")
    for name, s in summary["splits"].items():
        print(f"  {name:12} {s['n']:6} rows   verified by a person: {s['human_verified']}")
    print("Leaks removed:", report["leaks_removed"], "| leak check passed")
    if not decisions:
        print("NOTE: no domain labels have been reviewed by a person yet (see 'review-sheet'). "
              "Results on the domain test set describe template-style data only.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build-domain", help="generate candidate evidence-specific pairs")
    p.add_argument("--scenarios", type=int, default=700)
    p.add_argument("--seed", type=int, default=42)
    p.set_defaults(func=cmd_build_domain)
    p = sub.add_parser("review-sheet", help="export a blind sample for human labelling")
    p.add_argument("--per-label", type=int, default=70)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(func=cmd_review_sheet)
    p = sub.add_parser("apply-review", help="record the labels a reviewer entered")
    p.add_argument("sheet")
    p.set_defaults(func=cmd_apply_review)
    p = sub.add_parser("prepare", help="clean, de-duplicate and split all data")
    p.add_argument("--domain-only", action="store_true", help="skip SNLI / MultiNLI (quick tests only)")
    p.add_argument("--nli-per-label", type=int, default=5000, help="training pairs per label from each of SNLI and MultiNLI")
    p.add_argument("--nli-eval-per-label", type=int, default=500, help="validation / test pairs per label per source")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--out-dir", default=str(DATA_DIR / "prepared"))
    p.set_defaults(func=cmd_prepare)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
