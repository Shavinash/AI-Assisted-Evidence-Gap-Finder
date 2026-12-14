"""Pure helpers for Phase 8 (no database, no web framework): feedback to training rows, leakage control, activation gate."""
import csv
import re
from pathlib import Path

LABELS = ("contradiction", "consistent", "neutral")
VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,39}$")
ROOT = Path(__file__).resolve().parent.parent
FEEDBACK_DIR = ROOT / "ml" / "data" / "feedback"
MODELS_DIR = ROOT / "models" / "contradiction"
PREPARED_DIR = ROOT / "ml" / "data" / "prepared"
EVAL_FILES = ("val.csv", "test_nli.csv", "test_domain.csv")
MIN_FEEDBACK_FOR_RETRAINING = 20
MIN_VERIFIED_FOR_GATE = 50


def _norm(text) -> str:
    return " ".join(str(text).lower().split())


def pair_id(a, b) -> frozenset:
    return frozenset((_norm(a), _norm(b)))


def feedback_label(verdict: str, predicted: str | None, corrected: str | None) -> str | None:
    """The label a reviewer's feedback stands for, or None if it does not define one."""
    if verdict == "correct":
        return predicted if predicted in LABELS else None
    if verdict == "incorrect":
        return corrected if corrected in LABELS and corrected != predicted else None
    return None


def build_training_rows(items: list[dict], eval_pairs: set) -> tuple[list[dict], dict]:
    """items: statement_a, statement_b, label. Pairs that occur in any evaluation split are dropped so reviewer
    feedback can never leak into the validation or test sets; duplicates and pairs with a conflicting label are dropped."""
    report = {"received": len(items), "kept": 0, "invalid": 0, "duplicate": 0, "conflicting": 0, "eval_overlap": 0}
    seen: dict[frozenset, dict] = {}
    conflicted: set = set()
    for it in items:
        a, b, label = it.get("statement_a"), it.get("statement_b"), it.get("label")
        if not a or not b or label not in LABELS:
            report["invalid"] += 1
            continue
        key = pair_id(a, b)
        if key in eval_pairs:
            report["eval_overlap"] += 1
        elif key not in seen:
            seen[key] = {"statement_a": a, "statement_b": b, "label": label, "source": "reviewer_feedback"}
        elif seen[key]["label"] == label:
            report["duplicate"] += 1
        else:
            conflicted.add(key)
    rows = [r for k, r in seen.items() if k not in conflicted]
    report["conflicting"] = len(conflicted)
    report["kept"] = len(rows)
    return rows, report


def load_eval_pairs(prepared_dir: Path = PREPARED_DIR) -> set:
    pairs = set()
    for name in EVAL_FILES:
        path = prepared_dir / name
        if path.is_file():
            with open(path, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    pairs.add(pair_id(row.get("statement_a", ""), row.get("statement_b", "")))
    return pairs


def write_feedback_csv(rows: list[dict], version: str, directory: Path | None = None) -> Path:
    directory = directory or FEEDBACK_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"feedback_{version}.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["statement_a", "statement_b", "label", "source"])
        w.writeheader()
        w.writerows(rows)
    return path


# ---------------------------------------------------------------- model activation gate
def gate_failures(info: dict, min_domain_f1: float = 0.80, min_nli_f1: float = 0.70) -> list[str]:
    """Same rules as ml.metrics.deployment_failures; empty list means the model may be activated."""
    failures = []
    if info.get("smoke_test"):
        failures.append("This model was trained as a smoke test on a small sample.")
    results = info.get("results") or {}
    domain, nli = results.get("domain_test"), results.get("nli_test")
    verified = results.get("domain_test_human_verified")
    if not domain:
        failures.append("There are no evidence-specific test results.")
    elif domain["macro_f1"] < min_domain_f1:
        failures.append(f"Evidence-specific macro F1 is {domain['macro_f1']:.3f}, below the required {min_domain_f1:.2f}.")
    if not nli:
        failures.append("There are no general (SNLI/MultiNLI) test results.")
    elif nli["macro_f1"] < min_nli_f1:
        failures.append(f"General NLI macro F1 is {nli['macro_f1']:.3f}, below the required {min_nli_f1:.2f}.")
    if verified and verified["n"] >= MIN_VERIFIED_FOR_GATE and verified["macro_f1"] < min_domain_f1:
        failures.append(f"Macro F1 on human-verified examples is {verified['macro_f1']:.3f}, below the required {min_domain_f1:.2f}.")
    return failures


