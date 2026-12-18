from __future__ import annotations

import base64
import time
from typing import Optional, Sequence, Tuple

import numpy as np

from desktop.models import LocalizedPosition, MovementDelta

try:
    import cv2
except ImportError:
    cv2 = None


def decode_base64_image(data_url_or_b64: str) -> Optional[np.ndarray]:
    """Decode a base64 JPEG/PNG string (or data URL) into an OpenCV BGR image."""
    if not data_url_or_b64 or cv2 is None:
        return None
    raw_b64 = data_url_or_b64
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        buf = base64.b64decode(raw_b64)
        arr = np.frombuffer(buf, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return img
    except Exception:
        return None


class MinimapTracker:
    """Tracks relative player movement by analyzing terrain scroll on the Genshin minimap.

    Uses OpenCV phase correlation on an annular (ring-masked) region of the minimap so
    the center player arrow and circular border do not bias movement estimation.
    """

    NORM_SIZE = 128

    def __init__(self, scale_factor: float = 1.0) -> None:
        self.scale_factor = scale_factor
        self._prev_patch: Optional[np.ndarray] = None
        self._low_corr_streak: int = 0
        self._ring_mask = self._build_ring_mask(self.NORM_SIZE)
        self._hann = (
            cv2.createHanningWindow((self.NORM_SIZE, self.NORM_SIZE), cv2.CV_32F)
            if cv2 is not None
            else np.ones((self.NORM_SIZE, self.NORM_SIZE), dtype=np.float32)
        )

    @staticmethod
    def _build_ring_mask(size: int) -> np.ndarray:
        yy, xx = np.ogrid[:size, :size]
        cx = cy = size / 2.0
        dist_sq = (xx - cx) ** 2 + (yy - cy) ** 2
        r_inner = (size * 0.17) ** 2  # mask out player arrow in center
        r_outer = (size * 0.44) ** 2  # mask out circular frame & compass icons
        mask = (dist_sq >= r_inner) & (dist_sq <= r_outer)
        return mask.astype(np.float32)

    def reset(self) -> None:
        self._prev_patch = None
        self._low_corr_streak = 0

    def _preprocess(self, minimap_bgr: np.ndarray) -> Optional[np.ndarray]:
        if minimap_bgr is None or minimap_bgr.size == 0 or cv2 is None:
            return None
        gray = cv2.cvtColor(minimap_bgr, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(
            gray, (self.NORM_SIZE, self.NORM_SIZE), interpolation=cv2.INTER_AREA
        ).astype(np.float32)

        # Detect Genshin loading screen (very bright white or solid black)
        mean_val = float(np.mean(resized))
        std_val = float(np.std(resized))
        if std_val < 5.0 or mean_val > 245.0 or mean_val < 8.0:
            return None

        masked = resized * self._ring_mask
        valid = masked[self._ring_mask > 0.5]
        if valid.size == 0:
            return None
        mean_v = float(np.mean(valid))
        std_v = float(np.std(valid)) + 1e-5
        normed = ((resized - mean_v) / std_v) * self._ring_mask * self._hann
        return normed.astype(np.float32)

    def update(self, minimap_bgr: np.ndarray, now: Optional[float] = None) -> Optional[MovementDelta]:
        """Compute player displacement (dx, dy) from the previous minimap frame."""
        ts = now if now is not None else time.time()
        patch = self._preprocess(minimap_bgr)

        if patch is None:
            if self._prev_patch is not None:
                self._prev_patch = None
                return MovementDelta(dx=0.0, dy=0.0, teleported=True, confidence=0.0, timestamp=ts)
            return None

        if self._prev_patch is None:
            self._prev_patch = patch
            return None

        (shift_x, shift_y), response = cv2.phaseCorrelate(self._prev_patch, patch)
        self._prev_patch = patch

        if response < 0.08:
            self._low_corr_streak += 1
            if self._low_corr_streak >= 2:
                self._low_corr_streak = 0
                return MovementDelta(
                    dx=0.0, dy=0.0, teleported=True, confidence=float(response), timestamp=ts
                )
            return None

        self._low_corr_streak = 0
        if response < 0.16:
            return None

        player_dx = -float(shift_x) * self.scale_factor
        player_dy = -float(shift_y) * self.scale_factor

        if abs(player_dx) > 28.0 * self.scale_factor or abs(player_dy) > 28.0 * self.scale_factor:
            return None

        if abs(player_dx) < 0.35 and abs(player_dy) < 0.35:
            return None

        return MovementDelta(
            dx=player_dx,
            dy=player_dy,
            teleported=False,
            confidence=float(response),
            timestamp=ts,
        )


class AutoLocalizer:
    """Automatically locates the player's minimap inside a HoYoLAB map viewport screenshot.

    Uses multi-scale masked template matching (TM_CCOEFF_NORMED) on terrain features so
    the user does not need to manually anchor their position with Alt+Click.
    """

    WORK_WIDTH = 640
    BASE_TEMPLATE_SIZE = 96
    DEFAULT_SCALES: Tuple[float, ...] = (0.35, 0.45, 0.56, 0.70, 0.85, 1.0, 1.2)

    def __init__(self, min_confidence: float = 0.42) -> None:
        self.min_confidence = min_confidence
        self._last_good_scale: Optional[float] = None

    @staticmethod
    def _build_u8_ring_mask(size: int) -> np.ndarray:
        yy, xx = np.ogrid[:size, :size]
        cx = cy = size / 2.0
        dist_sq = (xx - cx) ** 2 + (yy - cy) ** 2
        r_inner = (size * 0.18) ** 2
        r_outer = (size * 0.43) ** 2
        mask = ((dist_sq >= r_inner) & (dist_sq <= r_outer)).astype(np.uint8) * 255
        return mask

    def locate(
        self,
        minimap_bgr: np.ndarray,
        map_viewport_bgr: np.ndarray,
        viewport_css_size: Optional[Tuple[int, int]] = None,
        scales: Optional[Sequence[float]] = None,
        now: Optional[float] = None,
    ) -> Optional[LocalizedPosition]:
        """Find where `minimap_bgr` appears inside `map_viewport_bgr`.

        Returns a LocalizedPosition in browser CSS viewport coordinates, or None if not confident.
        """
        if cv2 is None or minimap_bgr is None or map_viewport_bgr is None:
            return None
        if minimap_bgr.size == 0 or map_viewport_bgr.size == 0:
            return None

        ts = now if now is not None else time.time()
        map_h, map_w = map_viewport_bgr.shape[:2]
        if map_w < 120 or map_h < 120:
            return None

        # Downscale map viewport to consistent working size for fast CPU matching
        work_scale = min(1.0, self.WORK_WIDTH / float(map_w))
        work_w = max(120, int(round(map_w * work_scale)))
        work_h = max(120, int(round(map_h * work_scale)))

        map_gray = cv2.cvtColor(map_viewport_bgr, cv2.COLOR_BGR2GRAY)
        if work_scale < 1.0:
            map_gray = cv2.resize(map_gray, (work_w, work_h), interpolation=cv2.INTER_AREA)
        # Mild blur reduces crisp map pin overlays and emphasizes terrain shape
        map_gray = cv2.GaussianBlur(map_gray, (3, 3), 0.8)

        mini_gray = cv2.cvtColor(minimap_bgr, cv2.COLOR_BGR2GRAY)
        if float(np.std(mini_gray)) < 6.0:
            return None
        mini_gray = cv2.GaussianBlur(mini_gray, (3, 3), 0.8)

        scale_candidates = list(scales or self.DEFAULT_SCALES)
        if self._last_good_scale is not None:
            # Refine around last known zoom level too
            for mult in (0.9, 1.0, 1.1):
                s = round(self._last_good_scale * mult, 3)
                if 0.25 <= s <= 1.5 and s not in scale_candidates:
                    scale_candidates.append(s)

        best_score = -1.0
        best_center = (0.0, 0.0)
        best_scale = 1.0

        for s in scale_candidates:
            tpl_size = int(round(self.BASE_TEMPLATE_SIZE * s))
            if tpl_size < 24 or tpl_size >= min(work_w, work_h) - 8:
                continue

            tpl = cv2.resize(mini_gray, (tpl_size, tpl_size), interpolation=cv2.INTER_AREA)
            mask = self._build_u8_ring_mask(tpl_size)

            try:
                res = cv2.matchTemplate(map_gray, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
            except Exception:
                res = cv2.matchTemplate(map_gray, tpl, cv2.TM_CCOEFF_NORMED)

            res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if float(max_val) > best_score:
                best_score = float(max_val)
                best_center = (max_loc[0] + tpl_size / 2.0, max_loc[1] + tpl_size / 2.0)
                best_scale = float(s)

        if best_score < self.min_confidence:
            return None

        self._last_good_scale = best_scale

        # Map working image coordinates back to browser CSS viewport coordinates
        css_w, css_h = viewport_css_size if viewport_css_size else (map_w, map_h)
        css_x = (best_center[0] / float(work_w)) * float(css_w)
        css_y = (best_center[1] / float(work_h)) * float(css_h)

        return LocalizedPosition(
            x=css_x,
            y=css_y,
            confidence=best_score,
            scale=best_scale,
            timestamp=ts,
        )
