from __future__ import annotations

import unittest

try:
    import numpy as np
    from desktop.minimap_tracker import AutoLocalizer, MinimapTracker, cv2
except ImportError:
    np = None
    AutoLocalizer = None
    MinimapTracker = None
    cv2 = None


@unittest.skipIf(cv2 is None or np is None, "OpenCV/NumPy not installed in local test environment")
class TestMinimapTracker(unittest.TestCase):
    def test_tracks_terrain_shift_direction(self) -> None:
        rng = np.random.default_rng(42)
        # Synthetic textured terrain map (256x256)
        terrain = rng.integers(40, 220, size=(256, 256, 3), dtype=np.uint8)
        terrain = cv2.GaussianBlur(terrain, (5, 5), 1.5)

        # Frame 1: viewport centered at (128, 128)
        f1 = terrain[64:192, 64:192].copy()
        # Player moves +6 px right, +4 px down -> minimap viewport moves +6, +4
        f2 = terrain[68:196, 70:198].copy()

        tracker = MinimapTracker(scale_factor=1.0)
        self.assertIsNone(tracker.update(f1, now=1.0))
        delta = tracker.update(f2, now=1.2)

        self.assertIsNotNone(delta)
        assert delta is not None
        self.assertFalse(delta.teleported)
        self.assertAlmostEqual(delta.dx, 6.0, delta=1.5)
        self.assertAlmostEqual(delta.dy, 4.0, delta=1.5)

    def test_detects_white_loading_screen_as_teleport(self) -> None:
        rng = np.random.default_rng(7)
        f1 = rng.integers(40, 200, size=(128, 128, 3), dtype=np.uint8)
        white = np.full((128, 128, 3), 252, dtype=np.uint8)

        tracker = MinimapTracker()
        tracker.update(f1, now=1.0)
        delta = tracker.update(white, now=1.2)

        self.assertIsNotNone(delta)
        assert delta is not None
        self.assertTrue(delta.teleported)

    def test_auto_localizer_finds_minimap_in_viewport(self) -> None:
        rng = np.random.default_rng(123)
        # Create a 640x480 synthetic textured map viewport
        map_img = rng.integers(30, 230, size=(480, 640, 3), dtype=np.uint8)
        map_img = cv2.GaussianBlur(map_img, (7, 7), 2.0)

        # Extract a 96x96 patch centered at (410, 260) as the player's minimap
        cx, cy = 410, 260
        half = 48
        minimap = map_img[cy - half : cy + half, cx - half : cx + half].copy()

        localizer = AutoLocalizer(min_confidence=0.4)
        loc = localizer.locate(minimap, map_img, viewport_css_size=(1280, 960), scales=(1.0,))
        self.assertIsNotNone(loc)
        assert loc is not None
        # Expected CSS coordinates are 2x map_img coordinates: (820, 520)
        self.assertAlmostEqual(loc.x, 820.0, delta=12.0)
        self.assertAlmostEqual(loc.y, 520.0, delta=12.0)


if __name__ == "__main__":
    unittest.main()
