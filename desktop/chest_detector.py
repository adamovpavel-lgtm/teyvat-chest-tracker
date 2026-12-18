from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any, Callable, List, Optional, Tuple
import uuid

from desktop.models import ChestEvent, ChestType

try:
    import cv2
except ImportError:
    cv2 = None

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None


# Patterns for Russian and English Genshin Impact chest interaction prompts
CHEST_PATTERNS: List[Tuple[ChestType, Tuple[str, ...]]] = [
    (
        ChestType.COMMON,
        (
            r"обычн\w*\s+сундук",
            r"common\s+chest",
        ),
    ),
    (
        ChestType.EXQUISITE,
        (
            r"богат\w*\s+сундук",
            r"exquisite\s+chest",
        ),
    ),
    (
        ChestType.PRECIOUS,
        (
            r"драгоцен\w*\s+сундук",
            r"precious\s+chest",
        ),
    ),
    (
        ChestType.LUXURIOUS,
        (
            r"роскошн\w*\s+сундук",
            r"luxurious\s+chest",
        ),
    ),
    (
        ChestType.REMARKABLE,
        (
            r"удивител\w*\s+сундук",
            r"remarkable\s+chest",
        ),
    ),
]

GENERIC_CHEST_PATTERN = re.compile(r"(сундук\w*|chest)", re.IGNORECASE)


def classify_chest_text(text: str) -> Optional[ChestType]:
    """Classify OCR text into a Genshin Impact ChestType, or None if not a chest prompt."""
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    for chest_type, patterns in CHEST_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, cleaned, re.IGNORECASE):
                return chest_type
    if GENERIC_CHEST_PATTERN.search(cleaned):
        return ChestType.UNKNOWN
    return None


@dataclass
class ActivePrompt:
    chest_type: ChestType
    raw_text: str
    confidence: float
    first_seen: float
    last_seen: float
    missing_frames: int = 0


class ChestDetector:
    """Detects chest opening events by watching the interaction prompt area on screen.

    Flow:
    1. Sees chest interaction prompt (e.g. "[F] Обычный сундук") via OCR.
    2. When the prompt disappears (or interact key 'F' is pressed while prompt is active),
       emits a ChestEvent with cooldown protection against duplicates.
    """

    def __init__(
        self,
        cooldown_sec: float = 3.5,
        confirm_timeout_sec: float = 4.0,
        ocr_callable: Optional[Callable[[np.ndarray], List[Tuple[str, float]]]] = None,
    ) -> None:
        self.cooldown_sec = cooldown_sec
        self.confirm_timeout_sec = confirm_timeout_sec
        self._custom_ocr = ocr_callable
        self._ocr_engine = None
        self.ocr_available = ocr_callable is not None

        if ocr_callable is None and RapidOCR is not None:
            try:
                self._ocr_engine = RapidOCR()
                self.ocr_available = True
            except Exception:
                self._ocr_engine = None
                self.ocr_available = False

        self._active_prompt: Optional[ActivePrompt] = None
        self._last_trigger_time: float = 0.0
        self._last_interact_press: float = 0.0

    def notify_interact_key(self, now: Optional[float] = None) -> Optional[ChestEvent]:
        """Notify detector that the user pressed the interact key (F).

        If a chest prompt was visible very recently, immediately confirms the chest opening.
        """
        ts = now if now is not None else time.time()
        self._last_interact_press = ts
        if self._active_prompt is not None and (ts - self._active_prompt.last_seen) <= 1.2:
            return self._emit_if_ready(self._active_prompt, ts, confidence_boost=0.1)
        return None

    def _run_ocr(self, roi_bgr: np.ndarray) -> List[Tuple[str, float]]:
        if self._custom_ocr is not None:
            return self._custom_ocr(roi_bgr)
        if self._ocr_engine is None:
            return []

        img = roi_bgr
        # Upscale small ROIs slightly to improve Cyrillic OCR readability
        if cv2 is not None and img.shape[0] < 180:
            img = cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)

        result, _ = self._ocr_engine(img)
        if not result:
            return []

        lines: List[Tuple[str, float]] = []
        for item in result:
            # RapidOCR item: [box, text, score]
            if len(item) >= 3:
                text = str(item[1])
                try:
                    score = float(item[2])
                except (TypeError, ValueError):
                    score = 0.8
                lines.append((text, score))
        return lines

    def _detect_prompt_in_roi(self, roi_bgr: np.ndarray) -> Optional[Tuple[ChestType, str, float]]:
        lines = self._run_ocr(roi_bgr)
        if not lines:
            return None

        # Check individual lines first for best precision
        for text, score in lines:
            ctype = classify_chest_text(text)
            if ctype is not None:
                return ctype, text, score

        # Fallback: join adjacent lines in case "Обычный" and "сундук" wrapped
        joined = " ".join(text for text, _ in lines)
        ctype = classify_chest_text(joined)
        if ctype is not None:
            avg_score = sum(s for _, s in lines) / max(1, len(lines))
            return ctype, joined, avg_score
        return None

    def process_roi(
        self,
        roi_bgr: np.ndarray,
        now: Optional[float] = None,
    ) -> Optional[ChestEvent]:
        """Process a cropped prompt ROI frame and return a ChestEvent when a chest is opened."""
        ts = now if now is not None else time.time()
        detected = self._detect_prompt_in_roi(roi_bgr)

        if detected is not None:
            ctype, raw_text, score = detected
            if self._active_prompt is None:
                self._active_prompt = ActivePrompt(
                    chest_type=ctype,
                    raw_text=raw_text,
                    confidence=score,
                    first_seen=ts,
                    last_seen=ts,
                    missing_frames=0,
                )
            else:
                # Upgrade UNKNOWN to specific chest type if OCR became clearer
                if self._active_prompt.chest_type == ChestType.UNKNOWN and ctype != ChestType.UNKNOWN:
                    self._active_prompt.chest_type = ctype
                self._active_prompt.raw_text = raw_text
                self._active_prompt.confidence = max(self._active_prompt.confidence, score)
                self._active_prompt.last_seen = ts
                self._active_prompt.missing_frames = 0
            return None

        # Prompt is not visible on this frame
        if self._active_prompt is None:
            return None

        self._active_prompt.missing_frames += 1

        # Wait 2 consecutive missing frames to avoid single-frame OCR flicker
        if self._active_prompt.missing_frames < 2:
            return None

        prompt = self._active_prompt
        self._active_prompt = None

        # Ignore stale prompts that timed out long ago
        if (ts - prompt.last_seen) > self.confirm_timeout_sec:
            return None

        # Boost confidence if interact key was pressed recently
        boost = 0.1 if (ts - self._last_interact_press) <= 1.5 else 0.0
        return self._emit_if_ready(prompt, ts, confidence_boost=boost)

    def _emit_if_ready(
        self,
        prompt: ActivePrompt,
        ts: float,
        confidence_boost: float = 0.0,
    ) -> Optional[ChestEvent]:
        if (ts - self._last_trigger_time) < self.cooldown_sec:
            self._active_prompt = None
            return None

        self._last_trigger_time = ts
        self._active_prompt = None
        return ChestEvent(
            event_id=uuid.uuid4().hex[:12],
            chest_type=prompt.chest_type,
            source="auto",
            confidence=min(1.0, prompt.confidence + confidence_boost),
            raw_text=prompt.raw_text,
            timestamp=ts,
        )

    @property
    def active_prompt_label(self) -> Optional[str]:
        if self._active_prompt is None:
            return None
        return self._active_prompt.chest_type.display_ru
