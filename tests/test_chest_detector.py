from __future__ import annotations

import unittest

from desktop.chest_detector import ChestDetector, classify_chest_text, classify_oculus_text
from desktop.models import ChestType, CollectibleType


class TestChestClassifier(unittest.TestCase):
    def test_russian_chest_names(self) -> None:
        self.assertEqual(classify_chest_text("Обычный сундук"), ChestType.COMMON)
        self.assertEqual(classify_chest_text("[F] Богатый сундук"), ChestType.EXQUISITE)
        self.assertEqual(classify_chest_text("Драгоценный сундук"), ChestType.PRECIOUS)
        self.assertEqual(classify_chest_text("Роскошный сундук"), ChestType.LUXURIOUS)
        self.assertEqual(classify_chest_text("Удивительный сундук"), ChestType.REMARKABLE)
        self.assertEqual(classify_chest_text("Сундук"), ChestType.UNKNOWN)

    def test_english_chest_names(self) -> None:
        self.assertEqual(classify_chest_text("Common Chest"), ChestType.COMMON)
        self.assertEqual(classify_chest_text("Exquisite Chest"), ChestType.EXQUISITE)
        self.assertEqual(classify_chest_text("Precious Chest"), ChestType.PRECIOUS)
        self.assertEqual(classify_chest_text("Luxurious Chest"), ChestType.LUXURIOUS)
        self.assertEqual(classify_chest_text("Remarkable Chest"), ChestType.REMARKABLE)

    def test_non_chest_prompts_ignored(self) -> None:
        self.assertIsNone(classify_chest_text("Закатник"))
        self.assertIsNone(classify_chest_text("Точка телепортации"))
        self.assertIsNone(classify_chest_text("Talk to Katheryne"))
        self.assertIsNone(classify_chest_text(""))


class TestChestDetectorStateMachine(unittest.TestCase):
    def test_triggers_when_prompt_disappears(self) -> None:
        ocr_outputs = [
            [("Обычный сундук", 0.92)],  # frame 1: prompt visible
            [("Обычный сундук", 0.94)],  # frame 2: still visible
            [],                          # frame 3: 1st missing frame (debounce)
            [],                          # frame 4: 2nd missing frame -> emit!
        ]
        idx = {"i": 0}

        def fake_ocr(_img):
            out = ocr_outputs[idx["i"]]
            idx["i"] += 1
            return out

        detector = ChestDetector(cooldown_sec=3.0, ocr_callable=fake_ocr)
        dummy = object()

        self.assertIsNone(detector.process_roi(dummy, now=10.0))
        self.assertIsNone(detector.process_roi(dummy, now=10.2))
        self.assertIsNone(detector.process_roi(dummy, now=10.4))
        event = detector.process_roi(dummy, now=10.6)

        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.chest_type, ChestType.COMMON)
        self.assertEqual(event.source, "auto")

    def test_triggers_immediately_on_f_key(self) -> None:
        detector = ChestDetector(
            cooldown_sec=3.0,
            ocr_callable=lambda _img: [("Драгоценный сундук", 0.88)],
        )
        dummy = object()

        self.assertIsNone(detector.process_roi(dummy, now=20.0))
        event = detector.notify_interact_key(now=20.3)

        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.chest_type, ChestType.PRECIOUS)
        self.assertGreaterEqual(event.confidence, 0.95)

    def test_cooldown_prevents_double_trigger(self) -> None:
        detector = ChestDetector(
            cooldown_sec=4.0,
            ocr_callable=lambda _img: [("Богатый сундук", 0.9)],
        )
        dummy = object()

        detector.process_roi(dummy, now=30.0)
        first = detector.notify_interact_key(now=30.2)
        self.assertIsNotNone(first)

        # Prompt still visible 1 second later -> must not trigger again
        detector.process_roi(dummy, now=31.0)
        second = detector.notify_interact_key(now=31.2)
        self.assertIsNone(second)


class TestOculusDetection(unittest.TestCase):
    def test_oculus_classification_ru_and_en(self) -> None:
        self.assertEqual(classify_oculus_text("Криокул ×1"), CollectibleType.CRYOCULUS)
        self.assertEqual(classify_oculus_text("Пирокул"), CollectibleType.PYROCULUS)
        self.assertEqual(classify_oculus_text("Гидрокул x1"), CollectibleType.HYDROCULUS)
        self.assertEqual(classify_oculus_text("Дендрокул"), CollectibleType.DENDROCULUS)
        self.assertEqual(classify_oculus_text("Электрокул"), CollectibleType.ELECTROCULUS)
        self.assertEqual(classify_oculus_text("Геокул"), CollectibleType.GEOCULUS)
        self.assertEqual(classify_oculus_text("Анемокул"), CollectibleType.ANEMOCULUS)
        self.assertEqual(classify_oculus_text("Cryoculus"), CollectibleType.CRYOCULUS)
        self.assertEqual(classify_oculus_text("Багровый агат ×1"), CollectibleType.CRIMSON_AGATE)
        self.assertIsNone(classify_oculus_text("Мята ×1"))

    def test_pickup_roi_emits_oculus_with_cooldown(self) -> None:
        detector = ChestDetector(
            oculus_cooldown_sec=5.0,
            ocr_callable=lambda _img: [("Криокул ×1", 0.96)],
        )
        dummy = object()
        first = detector.process_pickup_roi(dummy, now=100.0)
        self.assertIsNotNone(first)
        assert first is not None
        self.assertEqual(first.chest_type, CollectibleType.CRYOCULUS)
        self.assertEqual(first.to_payload()["category"], "oculus")

        # Toast still fading 2 seconds later -> blocked by cooldown
        second = detector.process_pickup_roi(dummy, now=102.0)
        self.assertIsNone(second)

        # Next Cryoculus 6 seconds later -> emits
        third = detector.process_pickup_roi(dummy, now=106.0)
        self.assertIsNotNone(third)


if __name__ == "__main__":
    unittest.main()
