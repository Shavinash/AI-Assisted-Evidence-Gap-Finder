"""Custom fine-tuned DistilBERT contradiction classifier (loaded only from a registered, activated model).

The score returned is the model's softmax output for the predicted label. It is a model score, not a
calibrated probability, and it says nothing about which statement is true.
"""
import json
import logging
from pathlib import Path

from .. import config
from .errors import ProcessingError

logger = logging.getLogger("egf.contradiction")


class NoActiveModelError(ProcessingError):
    pass


class ContradictionClassifier:
    def __init__(self, model_dir: Path, version: str, device: str = "cpu", max_length: int = 128):
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
        except ImportError as exc:
            raise ProcessingError(f"The contradiction model needs torch and transformers ({exc}).") from exc
        if not (model_dir / "config.json").is_file():
            raise NoActiveModelError(f"Model files for version {version} are missing at {model_dir}.")
        self._torch = torch
        self.version = version
        self.max_length = max_length
        self.device = device if (device != "cuda" or torch.cuda.is_available()) else "cpu"
        self.tokenizer = AutoTokenizer.from_pretrained(str(model_dir))
        self.model = AutoModelForSequenceClassification.from_pretrained(str(model_dir)).to(self.device).eval()
        self.labels = [self.model.config.id2label[i] for i in range(self.model.config.num_labels)]

    def predict(self, pairs: list[tuple[str, str]], batch_size: int = 32) -> list[dict]:
        """Return, per (statement_a, statement_b) pair, the predicted label, its softmax score and all scores."""
        results = []
        for i in range(0, len(pairs), batch_size):
            chunk = pairs[i:i + batch_size]
            enc = self.tokenizer([a for a, _ in chunk], [b for _, b in chunk], truncation=True,
                                 max_length=self.max_length, padding=True, return_tensors="pt").to(self.device)
            with self._torch.no_grad():
                probs = self._torch.softmax(self.model(**enc).logits, dim=-1).cpu().tolist()
            for p in probs:
                best = max(range(len(p)), key=p.__getitem__)
                results.append({"label": self.labels[best], "score": p[best],
                                "scores": {self.labels[k]: p[k] for k in range(len(p))}})
        return results


def load_active(db) -> ContradictionClassifier:
    """Load the model version marked active in the database; fail clearly if there is none."""
    from sqlalchemy import select
    from ..models import ModelVersion

    row = db.scalar(select(ModelVersion).where(ModelVersion.is_active.is_(True)))
    if row is None:
        raise NoActiveModelError("No contradiction model has been activated. Train and register one first "
                                 "(python -m ml.train, then python -m ml.register <version> --activate).")
    path = Path(row.path)
    return ContradictionClassifier(path if path.is_absolute() else config.BASE_DIR / path, row.version,
                                   device=config.MODEL_DEVICE)
