from __future__ import annotations

from dataclasses import dataclass
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid

from desktop.models import ChestEvent, ChestType, CollectibleType
from desktop.win_ocr import WindowsNativeOCR

try:
    import cv2
except ImportError:
    cv2 = None

try:
    from rapidocr_onnxruntime import RapidOCR
except ImportError:
    RapidOCR = None


# Patterns for Russian and English Genshin Impact chest interaction prompts
CHEST_PATTERNS: List[Tuple[CollectibleType, Tuple[str, ...]]] = [
    (
        CollectibleType.COMMON,
        (
            r"обычн\w*\s+сундук",
            r"common\s+chest",
        ),
    ),
    (
        CollectibleType.EXQUISITE,
        (
            r"богат\w*\s+сундук",
            r"exquisite\s+chest",
        ),
    ),
    (
        CollectibleType.PRECIOUS,
        (
            r"драгоцен\w*\s+сундук",
            r"precious\s+chest",
        ),
    ),
    (
        CollectibleType.LUXURIOUS,
        (
            r"роскошн\w*\s+сундук",
            r"luxurious\s+chest",
        ),
    ),
    (
        CollectibleType.REMARKABLE,
        (
            r"удивител\w*\s+сундук",
            r"remarkable\s+chest",
        ),
    ),
]

# Patterns for Oculi and similar auto-pickup collectibles (left-side pickup toast)
OCULUS_PATTERNS: List[Tuple[CollectibleType, Tuple[str, ...]]] = [
    (CollectibleType.CRYOCULUS, (r"криокул\w*", r"cryoculus")),
    (CollectibleType.PYROCULUS, (r"пирокул\w*", r"pyroculus")),
    (CollectibleType.HYDROCULUS, (r"гидрокул\w*", r"hydroculus")),
    (CollectibleType.DENDROCULUS, (r"дендрокул\w*", r"dendroculus")),
    (CollectibleType.ELECTROCULUS, (r"электрокул\w*", r"electroculus")),
    (CollectibleType.GEOCULUS, (r"геокул\w*", r"geoculus")),
    (CollectibleType.ANEMOCULUS, (r"анемокул\w*", r"anemoculus")),
    (CollectibleType.CRIMSON_AGATE, (r"багров\w*\s+агат", r"crimson\s+agate")),
    (CollectibleType.LUMENSPAR, (r"светоносн\w*\s+кристалл", r"lumenspar")),
    (CollectibleType.SPIRIT_CARP, (r"духовн\w*\s+карп", r"spirit\s+carp")),
]

GENERIC_CHEST_PATTERN = re.compile(r"(сундук\w*|chest)", re.IGNORECASE)
GENERIC_OCULUS_PATTERN = re.compile(r"(окул\w*|oculus)", re.IGNORECASE)


def classify_chest_text(text: str) -> Optional[CollectibleType]:
    """Classify OCR text into a Genshin Impact chest CollectibleType, or None."""
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    for chest_type, patterns in CHEST_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, cleaned, re.IGNORECASE):
                return chest_type
    if GENERIC_CHEST_PATTERN.search(cleaned):
        return CollectibleType.CHEST_UNKNOWN
    return None


def classify_oculus_text(text: str) -> Optional[CollectibleType]:
    """Classify left-side pickup toast OCR text into an Oculus CollectibleType, or None."""
    if not text:
        return None
    cleaned = re.sub(r"\s+", " ", text.strip().lower())
    for oculus_type, patterns in OCULUS_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, cleaned, re.IGNORECASE):
                return oculus_type
    if GENERIC_OCULUS_PATTERN.search(cleaned):
        return CollectibleType.OCULUS_UNKNOWN
    return None


@dataclass
class ActivePrompt:
    chest_type: CollectibleType
    raw_text: str
    confidence: float
    first_seen: float
    last_seen: float
    missing_frames: int = 0


class ChestDetector:
    """Detects chest openings (right prompt) and Oculus pickups (left pickup toast)."""

    def __init__(
        self,
        cooldown_sec: float = 3.5,
        oculus_cooldown_sec: float = 6.0,
        confirm_timeout_sec: float = 4.0,
        ocr_callable: Optional[Callable[[Any], List[Tuple[str, float]]]] = None,
    ) -> None:
        self.cooldown_sec = cooldown_sec
        self.oculus_cooldown_sec = oculus_cooldown_sec
        self.confirm_timeout_sec = confirm_timeout_sec
        self._custom_ocr = ocr_callable
        self._win_ocr = None
        self._ocr_engine = None
        self.ocr_available = ocr_callable is not None

        if ocr_callable is None:
            # Prefer Windows 10/11 built-in OCR (native Cyrillic/Russian support!)
            win_ocr = WindowsNativeOCR()
            if win_ocr.available:
                self._win_ocr = win_ocr
                self.ocr_available = True
            elif RapidOCR is not None:
                try:
                    self._ocr_engine = RapidOCR()
                    self.ocr_available = True
                except Exception:
                    self._ocr_engine = None
                    self.ocr_available = False

        self._active_prompt: Optional[ActivePrompt] = None
        self._last_trigger_time: float = 0.0
        self._last_interact_press: float = 0.0
        self._last_oculus_trigger: Dict[CollectibleType, float] = {}

    def notify_interact_key(self, now: Optional[float] = None) -> Optional[ChestEvent]:
        """Notify detector that the user pressed the interact key (F)."""
        ts = now if now is not None else time.time()
        self._last_interact_press = ts
        if self._active_prompt is not None and (ts - self._active_prompt.last_seen) <= 1.2:
            return self._emit_if_ready(self._active_prompt, ts, confidence_boost=0.1)
        return None

    def _run_ocr(self, roi_bgr: Any) -> List[Tuple[str, float]]:
        if self._custom_ocr is not None:
            return self._custom_ocr(roi_bgr)
        if self._win_ocr is not None:
            return self._win_ocr.recognize(roi_bgr)
        if self._ocr_engine is None:
            return []

        img = roi_bgr
        if cv2 is not None and hasattr(img, "shape") and img.shape[0] < 180:
            img = cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)

        result, _ = self._ocr_engine(img)
        if not result:
            return []

        lines: List[Tuple[str, float]] = []
        for item in result:
            if len(item) >= 3:
                text = str(item[1])
                try:
                    score = float(item[2])
                except (TypeError, ValueError):
                    score = 0.8
                lines.append((text, score))
        return lines

    def _detect_prompt_in_roi(self, roi_bgr: Any) -> Optional[Tuple[CollectibleType, str, float]]:
        lines = self._run_ocr(roi_bgr)
        if not lines:
            return None

        for text, score in lines:
            ctype = classify_chest_text(text)
            if ctype is not None:
                return ctype, text, score

        joined = " ".join(text for text, _ in lines)
        ctype = classify_chest_text(joined)
        if ctype is not None:
            avg_score = sum(s for _, s in lines) / max(1, len(lines))
            return ctype, joined, avg_score
        return None

    def process_pickup_roi(
        self,
        pickup_bgr: Any,
        now: Optional[float] = None,
    ) -> Optional[ChestEvent]:
        """Watch the left-side pickup notification area for Oculi (Криокул, Анемокул, etc.)."""
        ts = now if now is not None else time.time()
        lines = self._run_ocr(pickup_bgr)
        if not lines:
            return None

        detected: Optional[Tuple[CollectibleType, str, float]] = None
        for text, score in lines:
            otype = classify_oculus_text(text)
            if otype is not None:
                detected = (otype, text, score)
                break

        if detected is None:
            joined = " ".join(text for text, _ in lines)
            otype = classify_oculus_text(joined)
            if otype is not None:
                avg_score = sum(s for _, s in lines) / max(1, len(lines))
                detected = (otype, joined, avg_score)

        if detected is None:
            return None

        otype, raw_text, score = detected
        last_ts = self._last_oculus_trigger.get(otype, 0.0)
        if (ts - last_ts) < self.oculus_cooldown_sec:
            return None

        self._last_oculus_trigger[otype] = ts
        return ChestEvent(
            event_id=uuid.uuid4().hex[:12],
            chest_type=otype,
            source="auto",
            confidence=min(1.0, score),
            raw_text=raw_text,
            timestamp=ts,
        )

    def process_roi(
        self,
        roi_bgr: Any,
        now: Optional[float] = None,
    ) -> Optional[ChestEvent]:
        """Process a cropped chest prompt ROI frame and return a ChestEvent when opened."""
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
                if (
                    self._active_prompt.chest_type == CollectibleType.CHEST_UNKNOWN
                    and ctype != CollectibleType.CHEST_UNKNOWN
                ):
                    self._active_prompt.chest_type = ctype
                self._active_prompt.raw_text = raw_text
                self._active_prompt.confidence = max(self._active_prompt.confidence, score)
                self._active_prompt.last_seen = ts
                self._active_prompt.missing_frames = 0
            return None

        if self._active_prompt is None:
            return None

        self._active_prompt.missing_frames += 1
        if self._active_prompt.missing_frames < 2:
            return None

        prompt = self._active_prompt
        self._active_prompt = None

        if (ts - prompt.last_seen) > self.confirm_timeout_sec:
            return None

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
