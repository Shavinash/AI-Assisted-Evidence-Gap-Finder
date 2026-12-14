"""Lazy loaders for the pretrained models. Each model loads on first use and is then cached.

All of these are pretrained, third-party models. None of them is the project's custom
fine-tuned contradiction classifier.
"""
import functools

from .. import config
from .errors import ProcessingError

INSTALL_HINT = "Run: pip install -r requirements.txt"


def _import(module: str, package: str):
    try:
        return __import__(module, fromlist=["_"])
    except ImportError:
        raise ProcessingError(f"The '{package}' package is not installed. {INSTALL_HINT}")


@functools.lru_cache(maxsize=1)
def get_nlp():
    spacy = _import("spacy", "spacy")
    try:
        return spacy.load(config.SPACY_MODEL)
    except OSError:
        raise ProcessingError(
            f"The spaCy language model '{config.SPACY_MODEL}' is missing. "
            f"Run: python -m spacy download {config.SPACY_MODEL}")


@functools.lru_cache(maxsize=1)
def _ocr_reader():
    easyocr = _import("easyocr", "easyocr")
    return easyocr.Reader(["en"], gpu=config.MODEL_DEVICE == "cuda", verbose=False)


def ocr_with_confidence(image_array) -> tuple[str, float | None]:
    """OCR a numpy image. Returns (text, mean confidence) with low-confidence fragments dropped."""
    results = _ocr_reader().readtext(image_array, detail=1, paragraph=False)
    kept = [(text.strip(), float(conf)) for _, text, conf in results if conf >= 0.3 and text.strip()]
    if not kept:
        return "", None
    return "\n".join(t for t, _ in kept), sum(c for _, c in kept) / len(kept)


def ocr_text(image_array) -> str:
    return ocr_with_confidence(image_array)[0]


@functools.lru_cache(maxsize=1)
def get_whisper():
    fw = _import("faster_whisper", "faster-whisper")
    compute = "float16" if config.MODEL_DEVICE == "cuda" else "int8"
    return fw.WhisperModel(config.WHISPER_MODEL, device=config.MODEL_DEVICE, compute_type=compute)


@functools.lru_cache(maxsize=1)
def get_yolo():
    ultralytics = _import("ultralytics", "ultralytics")
    return ultralytics.YOLO(config.YOLO_MODEL)


@functools.lru_cache(maxsize=1)
def get_captioner():
    transformers = _import("transformers", "transformers")
    _import("torch", "torch")
    processor = transformers.BlipProcessor.from_pretrained(config.CAPTION_MODEL)
    model = transformers.BlipForConditionalGeneration.from_pretrained(config.CAPTION_MODEL)
    model.to(config.MODEL_DEVICE).eval()
    return processor, model
