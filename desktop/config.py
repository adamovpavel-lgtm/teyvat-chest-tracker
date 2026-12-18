from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Tuple


DEFAULT_CONFIG_PATH = Path.home() / ".teyvat_chest_tracker" / "config.json"


@dataclass
class AppConfig:
    ws_host: str = "127.0.0.1"
    ws_port: int = 17420
    capture_fps: float = 5.0
    monitor_index: int = 1  # mss monitor index (1 = primary)
    auto_detect_chest: bool = True
    auto_detect_oculus: bool = True
    auto_localize_position: bool = True
    auto_mark_in_browser: bool = True
    track_minimap: bool = True
    chest_cooldown_sec: float = 3.5
    oculus_cooldown_sec: float = 6.0
    prompt_confirm_timeout_sec: float = 4.0
    localize_interval_sec: float = 2.5
    minimap_scale_factor: float = 1.0
    hotkey_mark: str = "f8"
    hotkey_toggle: str = "f9"
    hotkey_undo: str = "f10"
    always_on_top: bool = False
    show_minimap_overlay: bool = True
    # Normalized ROI boxes (x1, y1, x2, y2) relative to Genshin 16:9 viewport
    # Right-center interaction prompt ("[F] Обычный сундук")
    prompt_roi: Tuple[float, float, float, float] = (0.55, 0.42, 0.80, 0.65)
    # Left-center pickup toast ("Криокул ×1", "Анемокул ×1")
    pickup_roi: Tuple[float, float, float, float] = (0.04, 0.34, 0.34, 0.72)
    # Top-left circular minimap
    minimap_roi: Tuple[float, float, float, float] = (0.025, 0.018, 0.145, 0.232)

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            cfg = cls()
            for key, value in data.items():
                if hasattr(cfg, key):
                    if (
                        key in ("prompt_roi", "pickup_roi", "minimap_roi")
                        and isinstance(value, list)
                        and len(value) == 4
                    ):
                        setattr(cfg, key, tuple(float(v) for v in value))
                    else:
                        setattr(cfg, key, value)
            return cfg
        except Exception:
            return cls()

    def save(self, path: Path = DEFAULT_CONFIG_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
