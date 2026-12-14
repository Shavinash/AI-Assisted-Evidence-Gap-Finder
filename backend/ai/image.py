"""Image analysis: YOLO detection, a vision-language caption, OCR and EXIF metadata (all pretrained).

Everything produced here is an automated observation, not a confirmed fact.
"""
from pathlib import Path

from .. import config
from .errors import ProcessingError
from .loaders import get_captioner, get_yolo, ocr_with_confidence

MAX_DETECTIONS = 100
EXIF_DATETIME_ORIGINAL = 36867
EXIF_IFD = 0x8769


def _open(path: Path):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ProcessingError("Pillow is not installed. Run: pip install -r requirements.txt")
    try:
        img = Image.open(path)
        img.load()
    except Exception:
        raise ProcessingError("The image could not be opened. It may be corrupted.")
    return img, ImageOps.exif_transpose(img).convert("RGB")


def capture_time(img) -> str | None:
    """Return the capture time recorded in the image's EXIF data, if any (unverified metadata)."""
    try:
        exif = img.getexif()
        value = exif.get_ifd(EXIF_IFD).get(EXIF_DATETIME_ORIGINAL) or exif.get(306)
    except Exception:
        return None
    if not value:
        return None
    value = str(value).strip()
    if len(value) >= 19 and value[4] == ":" and value[7] == ":":
        value = value[:4] + "-" + value[5:7] + "-" + value[8:10] + value[10:]
    return value or None


def detect_objects(path: Path) -> list[dict]:
    model = get_yolo()
    result = model.predict(str(path), conf=config.YOLO_MIN_CONFIDENCE, device=config.MODEL_DEVICE,
                           verbose=False)[0]
    detections = []
    for box in result.boxes[:MAX_DETECTIONS]:
        detections.append({
            "label": str(result.names[int(box.cls[0])]),
            "confidence": round(float(box.conf[0]), 4),
            "bbox": [round(float(v)) for v in box.xyxy[0].tolist()],
        })
    detections.sort(key=lambda d: d["confidence"], reverse=True)
    return detections


def caption_image(rgb_image) -> str:
    import torch

    processor, model = get_captioner()
    inputs = processor(images=rgb_image, return_tensors="pt").to(config.MODEL_DEVICE)
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=40, num_beams=3)
    return processor.decode(out[0], skip_special_tokens=True).strip()


def read_text(rgb_image) -> tuple[str, float | None]:
    import numpy as np

    return ocr_with_confidence(np.asarray(rgb_image))


def analyse(path: Path) -> dict:
    """Run every image step independently so that one failure does not lose the others."""
    img, rgb = _open(path)
    out = {"detections": [], "caption": None, "ocr": ("", None), "capture_time": capture_time(img),
           "errors": []}
    steps = (
        ("object detection", "detections", lambda: detect_objects(path)),
        ("image description", "caption", lambda: caption_image(rgb)),
        ("text recognition", "ocr", lambda: read_text(rgb)),
    )
    for name, key, fn in steps:
        try:
            out[key] = fn()
        except ProcessingError as exc:
            out["errors"].append(f"{name}: {exc}")
        except Exception as exc:  # model or runtime failure
            out["errors"].append(f"{name} failed ({exc.__class__.__name__}: {exc})")
    if len(out["errors"]) == len(steps):
        raise ProcessingError("Image analysis failed. " + " ".join(out["errors"]))
    return out
