"""Try a trained model on a statement pair.

  python -m ml.predict <version> "The meeting was on 5 March." "The meeting took place on 9 March."
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    ap.add_argument("statement_a")
    ap.add_argument("statement_b")
    args = ap.parse_args(argv)
    model_dir = ROOT / "models" / "contradiction" / args.version
    if not (model_dir / "config.json").is_file():
        sys.exit(f"No model at {model_dir}")
    from backend.ai.contradiction import ContradictionClassifier

    result = ContradictionClassifier(model_dir, args.version).predict([(args.statement_a, args.statement_b)])[0]
    print(f"Prediction: {result['label']}  (model score {result['score']:.3f}, not a calibrated probability)")
    for name, score in sorted(result["scores"].items(), key=lambda kv: -kv[1]):
        print(f"  {name:14} {score:.3f}")


if __name__ == "__main__":
    main()
