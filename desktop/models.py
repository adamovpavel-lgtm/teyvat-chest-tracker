from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import time
from typing import Any, Dict, List, Optional


class CollectibleType(str, Enum):
    # Chests
    COMMON = "common"
    EXQUISITE = "exquisite"
    PRECIOUS = "precious"
    LUXURIOUS = "luxurious"
    REMARKABLE = "remarkable"
    CHEST_UNKNOWN = "unknown"
    UNKNOWN = "unknown"

    # Oculi & regional collectibles
    ANEMOCULUS = "anemoculus"
    GEOCULUS = "geoculus"
    ELECTROCULUS = "electroculus"
    DENDROCULUS = "dendroculus"
    HYDROCULUS = "hydroculus"
    PYROCULUS = "pyroculus"
    CRYOCULUS = "cryoculus"
    CRIMSON_AGATE = "crimson_agate"
    LUMENSPAR = "lumenspar"
    SPIRIT_CARP = "spirit_carp"
    OCULUS_UNKNOWN = "oculus_unknown"

    @property
    def is_oculus(self) -> bool:
        return self in {
            CollectibleType.ANEMOCULUS,
            CollectibleType.GEOCULUS,
            CollectibleType.ELECTROCULUS,
            CollectibleType.DENDROCULUS,
            CollectibleType.HYDROCULUS,
            CollectibleType.PYROCULUS,
            CollectibleType.CRYOCULUS,
            CollectibleType.CRIMSON_AGATE,
            CollectibleType.LUMENSPAR,
            CollectibleType.SPIRIT_CARP,
            CollectibleType.OCULUS_UNKNOWN,
        }

    @property
    def display_ru(self) -> str:
        mapping = {
            CollectibleType.COMMON: "Обычный сундук",
            CollectibleType.EXQUISITE: "Богатый сундук",
            CollectibleType.PRECIOUS: "Драгоценный сундук",
            CollectibleType.LUXURIOUS: "Роскошный сундук",
            CollectibleType.REMARKABLE: "Удивительный сундук",
            CollectibleType.CHEST_UNKNOWN: "Сундук / Окул",
            CollectibleType.ANEMOCULUS: "Анемокул",
            CollectibleType.GEOCULUS: "Геокул",
            CollectibleType.ELECTROCULUS: "Электрокул",
            CollectibleType.DENDROCULUS: "Дендрокул",
            CollectibleType.HYDROCULUS: "Гидрокул",
            CollectibleType.PYROCULUS: "Пирокул",
            CollectibleType.CRYOCULUS: "Криокул",
            CollectibleType.CRIMSON_AGATE: "Багровый агат",
            CollectibleType.LUMENSPAR: "Светоносный кристалл",
            CollectibleType.SPIRIT_CARP: "Духовный карп",
            CollectibleType.OCULUS_UNKNOWN: "Окул",
        }
        return mapping[self]

    @property
    def hoyolab_keywords(self) -> List[str]:
        """Keywords used in the browser extension to match HoYoLAB pin labels."""
        mapping = {
            CollectibleType.COMMON: ["обычный сундук", "common chest"],
            CollectibleType.EXQUISITE: ["богатый сундук", "exquisite chest"],
            CollectibleType.PRECIOUS: ["драгоценный сундук", "precious chest"],
            CollectibleType.LUXURIOUS: ["роскошный сундук", "luxurious chest"],
            CollectibleType.REMARKABLE: ["удивительный сундук", "remarkable chest"],
            CollectibleType.CHEST_UNKNOWN: ["сундук", "chest", "окул", "oculus", "агат", "карп"],
            CollectibleType.ANEMOCULUS: ["анемокул", "anemoculus"],
            CollectibleType.GEOCULUS: ["геокул", "geoculus"],
            CollectibleType.ELECTROCULUS: ["электрокул", "electroculus"],
            CollectibleType.DENDROCULUS: ["дендрокул", "dendroculus"],
            CollectibleType.HYDROCULUS: ["гидрокул", "hydroculus"],
            CollectibleType.PYROCULUS: ["пирокул", "pyroculus"],
            CollectibleType.CRYOCULUS: ["криокул", "cryoculus"],
            CollectibleType.CRIMSON_AGATE: ["багровый агат", "crimson agate"],
            CollectibleType.LUMENSPAR: ["светоносный кристалл", "lumenspar"],
            CollectibleType.SPIRIT_CARP: ["духовный карп", "spirit carp"],
            CollectibleType.OCULUS_UNKNOWN: ["окул", "oculus"],
        }
        return mapping[self]


# Backward-compatible alias
ChestType = CollectibleType


@dataclass
class ChestEvent:
    event_id: str
    chest_type: CollectibleType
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
            "category": "oculus" if self.chest_type.is_oculus else "chest",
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
class LocalizedPosition:
    x: float
    y: float
    confidence: float
    scale: float
    timestamp: float = field(default_factory=time.time)

    def to_payload(self) -> Dict[str, Any]:
        return {
            "type": "player_position",
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "confidence": round(self.confidence, 3),
            "scale": round(self.scale, 3),
            "auto": True,
            "timestamp": self.timestamp,
        }


@dataclass
class TrackerStatus:
    watching: bool = False
    genshin_detected: bool = False
    browser_connected: bool = False
    ocr_available: bool = False
    position_locked: bool = False
    last_chest: Optional[str] = None
    total_marked: int = 0
    fps: float = 0.0
    message: str = "Готов к работе"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
