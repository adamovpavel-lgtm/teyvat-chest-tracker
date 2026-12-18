from __future__ import annotations

import asyncio
import sys
from typing import Any, List, Tuple

try:
    import cv2
except ImportError:
    cv2 = None


class WindowsNativeOCR:
    """Uses Windows 10/11 built-in OCR (Windows.Media.Ocr) for accurate Russian + English text."""

    def __init__(self) -> None:
        self.available = False
        self._engine = None
        self._loop = None
        if sys.platform != "win32":
            return
        try:
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine

            # Prefer Russian language pack first (for Russian Genshin Impact UI)
            engine = None
            for tag in ("ru", "ru-RU", "en-US", "en"):
                try:
                    lang = Language(tag)
                    if OcrEngine.is_language_supported(lang):
                        engine = OcrEngine.try_create_from_language(lang)
                        if engine is not None:
                            break
                except Exception:
                    continue

            if engine is None:
                engine = OcrEngine.try_create_from_user_profile_languages()

            if engine is not None:
                self._engine = engine
                self._loop = asyncio.new_event_loop()
                self.available = True
        except Exception:
            self.available = False
            self._engine = None

    def recognize(self, bgr_img: Any) -> List[Tuple[str, float]]:
        if not self.available or self._engine is None or self._loop is None or cv2 is None:
            return []
        try:
            return self._loop.run_until_complete(self._recognize_async(bgr_img))
        except Exception:
            return []

    async def _recognize_async(self, bgr_img: Any) -> List[Tuple[str, float]]:
        from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.storage.streams import DataWriter

        img = bgr_img
        if img.shape[0] < 160:
            img = cv2.resize(img, None, fx=1.6, fy=1.6, interpolation=cv2.INTER_CUBIC)

        bgra = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
        h, w = bgra.shape[:2]

        writer = DataWriter()
        writer.write_bytes(bgra.tobytes())
        ibuf = writer.detach_buffer()

        bitmap = SoftwareBitmap.create_copy_from_buffer(ibuf, BitmapPixelFormat.BGRA8, w, h)
        result = await self._engine.recognize_async(bitmap)

        lines: List[Tuple[str, float]] = []
        if result and result.lines:
            for line in result.lines:
                txt = (line.text or "").strip()
                if txt:
                    lines.append((txt, 0.92))
        return lines
