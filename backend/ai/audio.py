"""Speech-to-text with Whisper (faster-whisper implementation, pretrained)."""
from pathlib import Path

from .. import config
from .errors import ProcessingError
from .loaders import get_whisper


def fmt_ts(seconds: float) -> str:
    s = int(max(seconds, 0))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def transcribe(path: Path) -> tuple[list[dict], str, str]:
    """Return (segments, full_text, model_label). Segments are {start, end, text, corrected}."""
    model = get_whisper()
    try:
        raw_segments, info = model.transcribe(str(path), vad_filter=True, beam_size=5)
        segments = [
            {"start": round(float(s.start), 2), "end": round(float(s.end), 2),
             "text": s.text.strip(), "corrected": None}
            for s in raw_segments if s.text.strip()
        ]
    except Exception as exc:
        raise ProcessingError(f"The audio could not be transcribed: {exc}")
    if not segments:
        raise ProcessingError("No speech was detected in this recording.")
    label = f"faster-whisper {config.WHISPER_MODEL} (pretrained), language: {info.language}"
    return segments, " ".join(s["text"] for s in segments), label


def effective_text(segment: dict) -> str:
    """The reviewed text for a segment: the user's correction if there is one, otherwise Whisper's."""
    return (segment.get("corrected") or segment["text"]).strip()


def units_from_segments(filename: str, segments: list[dict]) -> list[dict]:
    return [{"ref": f"{filename} @{fmt_ts(s['start'])}", "text": effective_text(s)} for s in segments]
