from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import time
from typing import Any, Dict, Optional


class ChestType(str, Enum):
    COMMON = "common"
    EXQUISITE = "exquisite"
    PRECIOUS = "precious"
    LUXURIOUS = "luxurious"
    REMARKABLE = "remarkable"
    UNKNOWN = "unknown"

    @property
    def display_ru(self) -> str:
        mapping = {
            ChestType.COMMON: "Обычный сундук",
            ChestType.EXQUISITE: "Богатый сундук",
            ChestType.PRECIOUS: "Драгоценный сундук",
            ChestType.LUXURIOUS: "Роскошный сундук",
            ChestType.REMARKABLE: "Удивительный сундук",
            ChestType.UNKNOWN: "Сундук",
        }
        return mapping[self]

    @property
    def hoyolab_keywords(self) -> list[str]:
        """Keywords used in the browser extension to match HoYoLAB pin labels."""
        mapping = {
            ChestType.COMMON: ["обычный сундук", "common chest"],
            ChestType.EXQUISITE: ["богатый сундук", "exquisite chest"],
            ChestType.PRECIOUS: ["драгоценный сундук", "precious chest"],
            ChestType.LUXURIOUS: ["роскошный сундук", "luxurious chest"],
            ChestType.REMARKABLE: ["удивительный сундук", "remarkable chest"],
            ChestType.UNKNOWN: ["сундук", "chest"],
        }
        return mapping[self]


@dataclass
class ChestEvent:
    event_id: str
    chest_type: ChestType
    source: str  # "auto" | "hotkey"
    confidence: float = 1.0
    raw_text: str = ""
    rel_dx: float = 0.0
    rel_dy: float = 0.0
    timestamp: float = field(default_factory=time.time)

    def to_payload(self) -> Dict[str, Any]:
        return {
            "type": "chest_opened",
            "event_id": self.event_id,
            "chest_type": self.chest_type.value,
            "chest_name_ru": self.chest_type.display_ru,
            "keywords": self.chest_type.hoyolab_keywords,
            "source": self.source,
            "confidence": round(self.confidence, 3),
            "raw_text": self.raw_text,
            "delta": {"dx": round(self.rel_dx, 2), "dy": round(self.rel_dy, 2)},
            "timestamp": self.timestamp,
        }


@dataclass
class MovementDelta:
    dx: float
    dy: float
    teleported: bool = False
    confidence: float = 0.0
    timestamp: float = field(default_factory=time.time)

    def to_payload(self) -> Dict[str, Any]:
        return {
            "type": "player_move",
            "dx": round(self.dx, 2),
            "dy": round(self.dy, 2),
            "teleported": self.teleported,
            "confidence": round(self.confidence, 3),
            "timestamp": self.timestamp,
        }


@dataclass
class TrackerStatus:
    watching: bool = False
    genshin_detected: bool = False
    browser_connected: bool = False
    ocr_available: bool = False
    last_chest: Optional[str] = None
    total_marked: int = 0
    fps: float = 0.0
    message: str = "Готов к работе"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
