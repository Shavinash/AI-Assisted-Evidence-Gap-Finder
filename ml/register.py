"""Record a trained model in the database and, only if it passes the evaluation gate, activate it.

  python -m ml.register <version>                register only (not used by the app yet)
  python -m ml.register <version> --activate     activate if the evaluation gate is passed
"""
import argparse
import json
import sys
from pathlib import Path

from . import metrics as M

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models" / "contradiction"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("version")
    ap.add_argument("--activate", action="store_true")
    ap.add_argument("--min-domain-f1", type=float, default=0.80)
    ap.add_argument("--min-nli-f1", type=float, default=0.70)
    args = ap.parse_args(argv)

    model_dir = MODELS_DIR / args.version
    metrics_file = model_dir / "metrics.json"
    if not (model_dir / "config.json").is_file() or not metrics_file.is_file():
        sys.exit(f"No trained model found at {model_dir}. Train one with: python -m ml.train")
    info = json.loads(metrics_file.read_text(encoding="utf-8"))

    failures = []
    if args.activate:
        if info.get("smoke_test"):
            failures.append("This model was trained as a smoke test on a small sample.")
        failures += M.deployment_failures(info["results"], args.min_domain_f1, args.min_nli_f1)
        if failures:
            print("Not activated:")
            for f in failures:
                print("  -", f)

    from sqlalchemy import select, update
    from backend.database import Base, SessionLocal, engine
    from backend.models import ModelVersion

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        row = db.scalar(select(ModelVersion).where(ModelVersion.version == args.version))
        if row is None:
            row = ModelVersion(version=args.version, path=str(model_dir.relative_to(ROOT)),
                               base_model=info["base_model"], metrics=info, is_active=False)
            db.add(row)
            print(f"Registered {args.version}.")
        else:
            row.metrics = info
            print(f"{args.version} was already registered; its metrics were refreshed.")
        if args.activate and not failures:
            db.execute(update(ModelVersion).where(ModelVersion.id != row.id).values(is_active=False))
            row.is_active = True
            print(f"Activated {args.version}. The contradiction analysis will use this model.")
        db.commit()
    if not args.activate:
        print("It is not active. Activate it with:  python -m ml.register " + args.version + " --activate")


if __name__ == "__main__":
    main()
