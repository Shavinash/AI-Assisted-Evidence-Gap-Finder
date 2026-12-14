"""Fine-tune DistilBERT as the contradiction classifier (the custom model of this project).

  python -m ml.train                         full run on the prepared data
  python -m ml.train --max-train-samples 2000 --epochs 1     quick smoke test

Input : ml/data/prepared/{train,val,test_nli,test_domain}.csv  (see ml.prepare_data)
Output: models/contradiction/<version>/  (weights, tokenizer, labels, metrics.json)
Nothing is activated here; use ml.register after reading metrics.json.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import metrics as M
from .prepare_data import DATA_DIR, pair_key, read_csv

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models" / "contradiction"
BASE_MODEL = "distilbert-base-uncased"
LABEL2ID = {name: i for i, name in enumerate(M.LABELS)}
ID2LABEL = {i: name for name, i in LABEL2ID.items()}


def load_split(path: Path) -> list[dict]:
    if not path.is_file():
        sys.exit(f"{path} not found. Run:  python -m ml.prepare_data prepare")
    return read_csv(path)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(DATA_DIR / "prepared"))
    ap.add_argument("--version", default=datetime.now(timezone.utc).strftime("v%Y%m%d-%H%M%S"))
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-5)
    ap.add_argument("--max-length", type=int, default=128)
    ap.add_argument("--max-train-samples", type=int, default=0, help="0 = use all (smoke tests only)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--extra-train", default="", help="CSV of approved reviewer feedback added to the TRAINING data only")
    args = ap.parse_args(argv)

    try:
        import numpy as np
        import torch
        from datasets import Dataset
        from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                                  Trainer, TrainingArguments, set_seed)
    except ImportError as exc:
        sys.exit(f"Missing package ({exc}). Run: pip install -r requirements.txt")

    out_dir = MODELS_DIR / args.version
    if out_dir.exists() and not args.overwrite:
        sys.exit(f"{out_dir} already exists. Choose another --version or pass --overwrite.")

    data = Path(args.data_dir)
    train_rows, val_rows = load_split(data / "train.csv"), load_split(data / "val.csv")
    test_nli, test_domain = load_split(data / "test_nli.csv"), load_split(data / "test_domain.csv")
    feedback_pairs = 0
    if args.extra_train:
        extra = read_csv(Path(args.extra_train))
        blocked = {pair_key(r["statement_a"], r["statement_b"]) for r in val_rows + test_nli + test_domain}
        kept = [r for r in extra if pair_key(r["statement_a"], r["statement_b"]) not in blocked
                and r.get("label") in LABEL2ID]
        print(f"Reviewer feedback: {len(kept)} of {len(extra)} pairs added to training "
              f"({len(extra) - len(kept)} dropped: invalid label or present in an evaluation split).")
        train_rows = train_rows + kept
        feedback_pairs = len(kept)
    if args.max_train_samples:
        import random
        random.Random(args.seed).shuffle(train_rows)
        train_rows = train_rows[:args.max_train_samples]
        print(f"WARNING: training on only {len(train_rows)} pairs; this is a smoke test, not a usable model.")
    if not train_rows or not val_rows:
        sys.exit("Training or validation data is empty.")

    set_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Device: {device}. Training pairs: {len(train_rows)}, validation: {len(val_rows)}.")
    if device == "cpu" and len(train_rows) > 8000:
        print("This will be slow on a CPU (hours). Consider --max-train-samples, fewer epochs, or Google Colab with a GPU.")

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)

    def to_dataset(rows):
        ds = Dataset.from_dict({"a": [r["statement_a"] for r in rows], "b": [r["statement_b"] for r in rows],
                                "labels": [LABEL2ID[r["label"]] for r in rows]})
        return ds.map(lambda x: tokenizer(x["a"], x["b"], truncation=True, max_length=args.max_length),
                      batched=True, remove_columns=["a", "b"])

    def compute_metrics(pred):
        m = M.report(pred.label_ids, np.argmax(pred.predictions, axis=-1))
        return {"accuracy": m["accuracy"], "macro_f1": m["macro_f1"]}

    model = AutoModelForSequenceClassification.from_pretrained(
        BASE_MODEL, num_labels=len(M.LABELS), id2label=ID2LABEL, label2id=LABEL2ID)
    training_args = TrainingArguments(
        output_dir=str(ROOT / "models" / "_checkpoints" / args.version),
        num_train_epochs=args.epochs, per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size * 2, learning_rate=args.lr, weight_decay=0.01,
        warmup_ratio=0.06, eval_strategy="epoch", save_strategy="epoch", save_total_limit=1,
        load_best_model_at_end=True, metric_for_best_model="macro_f1", greater_is_better=True,
        fp16=(device == "cuda"), dataloader_num_workers=0, report_to="none", seed=args.seed,
        logging_steps=50)
    trainer = Trainer(model=model, args=training_args, train_dataset=to_dataset(train_rows),
                      eval_dataset=to_dataset(val_rows), processing_class=tokenizer,
                      data_collator=DataCollatorWithPadding(tokenizer), compute_metrics=compute_metrics)
    trainer.train()

    def evaluate(rows):
        if not rows:
            return None
        pred = trainer.predict(to_dataset(rows))
        return M.report([LABEL2ID[r["label"]] for r in rows], np.argmax(pred.predictions, axis=-1))

    results = {
        "validation": evaluate(val_rows),
        "nli_test": evaluate(test_nli),
        "domain_test": evaluate(test_domain),
        "domain_test_unseen_phrasing": evaluate([r for r in test_domain if r["unseen_phrasing"]]),
        "domain_test_human_verified": evaluate([r for r in test_domain if r["human_verified"]]),
    }
    results = {k: v for k, v in results.items() if v}

    out_dir.mkdir(parents=True, exist_ok=True)
    trainer.save_model(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))
    (out_dir / "metrics.json").write_text(json.dumps({
        "version": args.version, "base_model": BASE_MODEL, "labels": list(M.LABELS),
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hyperparameters": {"epochs": args.epochs, "batch_size": args.batch_size, "learning_rate": args.lr,
                            "max_length": args.max_length, "seed": args.seed},
        "training_pairs": len(train_rows), "reviewer_feedback_pairs": feedback_pairs, "smoke_test": bool(args.max_train_samples),
        "data_summary": json.loads((data / "summary.json").read_text(encoding="utf-8"))
        if (data / "summary.json").is_file() else None,
        "results": results,
        "caveats": ["Evidence-specific labels are template-generated; only rows marked human_verified were "
                    "checked by a person.",
                    "Scores on the evidence-specific test set measure generalisation to unseen scenarios and "
                    "phrasings in the same style, not reliability on real legal evidence.",
                    "SNLI / MultiNLI scores do not show reliability in the legal domain.",
                    "Model scores are softmax outputs and are not calibrated probabilities."],
    }, indent=2), encoding="utf-8")

    print(f"\nSaved model to {out_dir}")
    for name, m in results.items():
        print(f"  {name:30} n={m['n']:5}  accuracy={m['accuracy']:.3f}  macro-F1={m['macro_f1']:.3f}")
    print("Review metrics.json, then register it:  python -m ml.register " + args.version)


if __name__ == "__main__":
    main()
