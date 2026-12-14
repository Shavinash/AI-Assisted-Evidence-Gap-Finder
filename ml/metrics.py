"""Evaluation metrics for the contradiction classifier (scikit-learn)."""
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support

LABELS = ("contradiction", "consistent", "neutral")  # id order used by the model: 0, 1, 2
MIN_VERIFIED_FOR_GATE = 50  # a human-verified subset smaller than this is too small to gate on


def report(y_true, y_pred) -> dict:
    """Accuracy, per-class precision / recall / F1, macro averages and the confusion matrix."""
    y_true, y_pred = np.asarray(y_true), np.asarray(y_pred)
    idx = list(range(len(LABELS)))
    p, r, f, support = precision_recall_fscore_support(y_true, y_pred, labels=idx, zero_division=0)
    mp, mr, mf, _ = precision_recall_fscore_support(y_true, y_pred, labels=idx, average="macro", zero_division=0)
    return {
        "n": int(len(y_true)),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_precision": float(mp),
        "macro_recall": float(mr),
        "macro_f1": float(mf),
        "per_class": {LABELS[i]: {"precision": float(p[i]), "recall": float(r[i]), "f1": float(f[i]),
                                  "support": int(support[i])} for i in idx},
        "confusion_matrix": {"labels": list(LABELS), "rows": "true label", "columns": "predicted label",
                             "matrix": confusion_matrix(y_true, y_pred, labels=idx).tolist()},
    }


def deployment_failures(metrics: dict, min_domain_f1: float, min_nli_f1: float) -> list[str]:
    """Reasons a trained model must NOT be activated yet. An empty list means it passed the gate."""
    failures = []
    domain = metrics.get("domain_test")
    nli = metrics.get("nli_test")
    verified = metrics.get("domain_test_human_verified")
    if not domain:
        failures.append("There are no evidence-specific test results.")
    elif domain["macro_f1"] < min_domain_f1:
        failures.append(f"Evidence-specific macro F1 is {domain['macro_f1']:.3f}, below the required {min_domain_f1:.2f}.")
    if not nli:
        failures.append("There are no general (SNLI/MultiNLI) test results; train without --domain-only.")
    elif nli["macro_f1"] < min_nli_f1:
        failures.append(f"General NLI macro F1 is {nli['macro_f1']:.3f}, below the required {min_nli_f1:.2f}.")
    if verified and verified["n"] >= MIN_VERIFIED_FOR_GATE and verified["macro_f1"] < min_domain_f1:
        failures.append(f"Macro F1 on human-verified evidence examples is {verified['macro_f1']:.3f}, "
                        f"below the required {min_domain_f1:.2f}.")
    return failures
