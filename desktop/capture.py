from __future__ import annotations

import ctypes
from dataclasses import dataclass
import sys
from typing import Optional, Tuple

import numpy as np

try:
    import mss
except ImportError:
    mss = None


GENSHIN_WINDOW_TITLES = (
    "Genshin Impact",
    "原神",
)


@dataclass
class WindowRect:
    left: int
    top: int
    width: int
    height: int
    found: bool = False
    is_foreground: bool = False

    def to_mss_monitor(self) -> dict:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }


def find_genshin_window() -> Optional[WindowRect]:
    """Locate the Genshin Impact window on Windows using passive Win32 API calls."""
    if sys.platform != "win32":
        return None

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    hwnd = 0
    for title in GENSHIN_WINDOW_TITLES:
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break

    if not hwnd:
        return None

    if user32.IsIconic(hwnd):
        return None

    rect = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None

    pt = POINT(rect.left, rect.top)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))

    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width < 320 or height < 240:
        return None

    fg_hwnd = user32.GetForegroundWindow()
    return WindowRect(
        left=pt.x,
        top=pt.y,
        width=width,
        height=height,
        found=True,
        is_foreground=(fg_hwnd == hwnd),
    )


class ScreenCapturer:
    """Safe, passive screen capturer using mss."""

    def __init__(self, monitor_index: int = 1) -> None:
        self.monitor_index = monitor_index
        self._sct = mss.mss() if mss is not None else None
        self.last_window: Optional[WindowRect] = None

    def close(self) -> None:
        if self._sct is not None:
            self._sct.close()
            self._sct = None

    def grab_frame(self) -> Tuple[Optional[np.ndarray], bool, bool]:
        """Capture Genshin Impact window (or fallback monitor) as BGR numpy array.

        Returns:
            (frame_bgr, genshin_window_detected, genshin_is_foreground)
        """
        if self._sct is None:
            return None, False, False

        win = find_genshin_window()
        self.last_window = win
        if win is not None and win.found:
            if not win.is_foreground:
                # Do NOT capture when user Alt-Tabbed to browser/desktop!
                return None, True, False
            region = win.to_mss_monitor()
            detected = True
            is_fg = True
        else:
            monitors = self._sct.monitors
            idx = self.monitor_index if self.monitor_index < len(monitors) else 1
            region = monitors[idx]
            detected = False
            is_fg = False

        raw = self._sct.grab(region)
        frame = np.asarray(raw, dtype=np.uint8)[:, :, :3].copy()
        return frame, detected, is_fg


def crop_normalized(
    frame: np.ndarray,
    roi: Tuple[float, float, float, float],
) -> np.ndarray:
    """Crop a normalized (x1, y1, x2, y2) ROI from an image."""
    h, w = frame.shape[:2]
    x1 = max(0, min(w - 1, int(round(roi[0] * w))))
    y1 = max(0, min(h - 1, int(round(roi[1] * h))))
    x2 = max(x1 + 1, min(w, int(round(roi[2] * w))))
    y2 = max(y1 + 1, min(h, int(round(roi[3] * h))))
    return frame[y1:y2, x1:x2]
