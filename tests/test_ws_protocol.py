from __future__ import annotations

import json
from pathlib import Path
import unittest

from desktop.config import AppConfig
from desktop.models import ChestEvent, ChestType, MovementDelta


class TestProtocolAndConfig(unittest.TestCase):
    def test_chest_event_payload_serializable(self) -> None:
        ev = ChestEvent(
            event_id="abc123",
            chest_type=ChestType.LUXURIOUS,
            source="auto",
            confidence=0.95,
            raw_text="Роскошный сундук",
        )
        payload = ev.to_payload()
        encoded = json.dumps(payload, ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["type"], "chest_opened")
        self.assertEqual(decoded["chest_type"], "luxurious")
        self.assertIn("роскошный сундук", decoded["keywords"])

    def test_movement_delta_payload(self) -> None:
        delta = MovementDelta(dx=4.25, dy=-2.5, teleported=False, confidence=0.72)
        payload = delta.to_payload()
        self.assertEqual(payload["type"], "player_move")
        self.assertEqual(payload["dx"], 4.25)
        self.assertEqual(payload["dy"], -2.5)

    def test_manifest_is_valid_json(self) -> None:
        manifest_path = Path(__file__).resolve().parent.parent / "extension" / "manifest.json"
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data["manifest_version"], 3)
        self.assertIn("https://act.hoyolab.com/*", data["host_permissions"])

    def test_config_roundtrip(self) -> None:
        tmp = Path("/tmp/test_tct_config.json")
        if tmp.exists():
            tmp.unlink()
        cfg = AppConfig(ws_port=18000, minimap_scale_factor=1.35)
        cfg.save(tmp)
        loaded = AppConfig.load(tmp)
        self.assertEqual(loaded.ws_port, 18000)
        self.assertAlmostEqual(loaded.minimap_scale_factor, 1.35)
        tmp.unlink()


if __name__ == "__main__":
    unittest.main()
