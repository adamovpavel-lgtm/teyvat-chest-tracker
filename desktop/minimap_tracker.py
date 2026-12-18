from __future__ import annotations

import time
from typing import Optional

import numpy as np

from desktop.models import MovementDelta

try:
    import cv2
except ImportError:
    cv2 = None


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

        # Normalize contrast inside the ring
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
            # Loading screen or invalid minimap -> likely teleporting
            if self._prev_patch is not None:
                self._prev_patch = None
                return MovementDelta(dx=0.0, dy=0.0, teleported=True, confidence=0.0, timestamp=ts)
            return None

        if self._prev_patch is None:
            self._prev_patch = patch
            return None

        (shift_x, shift_y), response = cv2.phaseCorrelate(self._prev_patch, patch)
        self._prev_patch = patch

        # Detect sudden scene jump (teleport / domain entry / map opened)
        if response < 0.08:
            self._low_corr_streak += 1
            if self._low_corr_streak >= 2:
                self._low_corr_streak = 0
                return MovementDelta(
                    dx=0.0, dy=0.0, teleported=True, confidence=float(response), timestamp=ts
                )
            return None

        self._low_corr_streak = 0

        # Ignore weak correlation or tiny sub-pixel jitter
        if response < 0.16:
            return None

        # Terrain shifts opposite to player movement direction
        player_dx = -float(shift_x) * self.scale_factor
        player_dy = -float(shift_y) * self.scale_factor

        # Clamp unrealistic single-frame jumps (e.g. menu open)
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
