import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
SECRET_KEY = os.environ.get("SECRET_KEY", "")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.environ.get("ACCESS_TOKEN_EXPIRE_MINUTES", "480"))
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").strip().lower()
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", "storage/evidence"))
if not UPLOAD_DIR.is_absolute():
    UPLOAD_DIR = BASE_DIR / UPLOAD_DIR
REPORT_DIR = UPLOAD_DIR.parent / "reports"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "100"))
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "false").lower() == "true"
COOKIE_NAME = "egf_token"

# Pretrained models used for evidence processing (all run locally; nothing is sent to external services).
MODEL_DEVICE = os.environ.get("MODEL_DEVICE", "cpu").strip().lower()  # cpu | cuda
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "base")
YOLO_MODEL = os.environ.get("YOLO_MODEL", "yolov8n.pt")
CAPTION_MODEL = os.environ.get("CAPTION_MODEL", "Salesforce/blip-image-captioning-base")
SPACY_MODEL = os.environ.get("SPACY_MODEL", "en_core_web_sm")
YOLO_MIN_CONFIDENCE = float(os.environ.get("YOLO_MIN_CONFIDENCE", "0.25"))
if MODEL_DEVICE not in ("cpu", "cuda"):
    raise RuntimeError("MODEL_DEVICE must be 'cpu' or 'cuda'.")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set. Copy .env.example to .env and configure it.")
if not SECRET_KEY or SECRET_KEY.startswith("change-this"):
    raise RuntimeError("SECRET_KEY is not set to a secure value in the environment.")
