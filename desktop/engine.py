from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple
import uuid

from desktop.capture import ScreenCapturer, crop_normalized
from desktop.chest_detector import ChestDetector
from desktop.config import AppConfig
from desktop.hotkeys import HotkeyManager
from desktop.minimap_tracker import AutoLocalizer, MinimapTracker, decode_base64_image
from desktop.models import ChestEvent, CollectibleType, TrackerStatus
from desktop.ws_server import LocalWebSocketBridge


class TrackerEngine:
    """Coordinates screen watching, chest/oculus detection, auto-localization, hotkeys, and WS."""

    def __init__(
        self,
        config: AppConfig,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[TrackerStatus], None]] = None,
        on_map_update: Optional[Callable[[Any, float, float], None]] = None,
        on_marked: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self.on_log = on_log
        self.on_status = on_status
        self.on_map_update = on_map_update
        self.on_marked = on_marked

        self.status = TrackerStatus()
        self._watching = False
        self._stop_thread = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self.detector = ChestDetector(
            cooldown_sec=config.chest_cooldown_sec,
            oculus_cooldown_sec=config.oculus_cooldown_sec,
            confirm_timeout_sec=config.prompt_confirm_timeout_sec,
        )
        self.status.ocr_available = self.detector.ocr_available

        self.minimap_tracker = MinimapTracker(scale_factor=config.minimap_scale_factor)
        self.localizer = AutoLocalizer(min_confidence=0.42)

        # Latest HoYoLAB map viewport snapshot sent by the browser extension
        self._map_lock = threading.Lock()
        self._latest_map_bgr: Optional[Any] = None
        self._latest_map_css_size: Optional[Tuple[int, int]] = None
        self._latest_norm_pos: Tuple[float, float] = (0.5, 0.5)
        self._last_localize_time: float = 0.0
        self._last_snapshot_request: float = 0.0

        self.ws = LocalWebSocketBridge(
            host=config.ws_host,
            port=config.ws_port,
            on_client_message=self._handle_browser_message,
            on_connection_change=self._handle_ws_connections,
        )

        self.hotkeys = HotkeyManager(
            hotkey_mark=config.hotkey_mark,
            hotkey_toggle=config.hotkey_toggle,
            hotkey_undo=config.hotkey_undo,
            on_mark=self.trigger_manual_mark,
            on_toggle=self.toggle_watching,
            on_undo=self.trigger_undo,
            on_interact_f=self._handle_interact_f,
        )

    def _log(self, msg: str) -> None:
        if self.on_log:
            self.on_log(msg)

    def _emit_status(self) -> None:
        if self.on_status:
            self.on_status(self.status)

    def start_services(self) -> None:
        """Start background WebSocket server and global hotkeys."""
        if self.ws.start():
            self._log(f"Сервер связи с браузером запущен: ws://{self.config.ws_host}:{self.config.ws_port}")
        else:
            self._log("Внимание: модуль websockets не установлен.")

        if self.hotkeys.start():
            self._log(
                f"Горячие клавиши: [{self.config.hotkey_mark.upper()}] отметить, "
                f"[{self.config.hotkey_toggle.upper()}] старт/пауза, "
                f"[{self.config.hotkey_undo.upper()}] отмена"
            )
        self._emit_status()

    def shutdown(self) -> None:
        self.stop_watching()
        self.hotkeys.stop()
        self.ws.stop()

    def start_watching(self) -> None:
        if self._watching:
            return
        self._watching = True
        self._stop_thread.clear()
        self.minimap_tracker.reset()
        self._last_localize_time = 0.0
        self.status.watching = True
        self.status.message = "Слежение включено — смотрю экран..."
        self._log("Слежение за экраном ВКЛЮЧЕНО (сундуки + окулы + автопозиция).")
        self.ws.broadcast({"type": "tracker_state", "watching": True})
        if self.config.auto_localize_position:
            self.ws.broadcast({"type": "request_map_snapshot"})
        self._worker = threading.Thread(target=self._watch_loop, name="screen-watcher", daemon=True)
        self._worker.start()
        self._emit_status()

    def stop_watching(self) -> None:
        if not self._watching:
            return
        self._watching = False
        self._stop_thread.set()
        if self._worker is not None:
            self._worker.join(timeout=2.0)
            self._worker = None
        self.status.watching = False
        self.status.fps = 0.0
        self.status.message = "Слежение на паузе"
        self._log("Слежение за экраном ОСТАНОВЛЕНО.")
        self.ws.broadcast({"type": "tracker_state", "watching": False})
        self._emit_status()

    def toggle_watching(self) -> None:
        if self._watching:
            self.stop_watching()
        else:
            self.start_watching()

    def trigger_manual_mark(self) -> None:
        """Manually mark the nearest chest or oculus (via hotkey or button)."""
        event = ChestEvent(
            event_id=uuid.uuid4().hex[:12],
            chest_type=CollectibleType.CHEST_UNKNOWN,
            source="hotkey",
            confidence=1.0,
            raw_text="Ручная отметка",
        )
        self._dispatch_chest_event(event)

    def trigger_undo(self) -> None:
        """Ask the browser extension to unmark the last marked pin."""
        self.ws.broadcast({"type": "undo_last"})
        self._log("Отправлена команда отмены последней отметки в браузер.")

    def request_relocalize(self) -> None:
        """Force immediate auto-localization against the HoYoLAB map."""
        self._last_localize_time = 0.0
        self.ws.broadcast({"type": "request_map_snapshot"})
        self._log("Запрос автоопределения позиции по карте HoYoLAB...")

    def _handle_interact_f(self) -> None:
        if not self._watching or not self.config.auto_detect_chest:
            return
        event = self.detector.notify_interact_key()
        if event is not None:
            self._dispatch_chest_event(event)

    def _dispatch_chest_event(self, event: ChestEvent) -> None:
        payload = event.to_payload()
        payload["auto_mark"] = self.config.auto_mark_in_browser
        self.ws.broadcast(payload)
        self.status.last_chest = event.chest_type.display_ru
        src_label = "авто" if event.source == "auto" else "клавиша"
        kind_label = "Окул" if event.chest_type.is_oculus else "Сундук"
        self._log(
            f"{kind_label} обнаружен ({src_label}): {event.chest_type.display_ru}"
            + (f" [{event.raw_text}]" if event.raw_text and event.source == "auto" else "")
        )
        if self.on_marked:
            self.on_marked(f"{event.chest_type.display_ru} отмечен!")
        self._emit_status()

    def _handle_ws_connections(self, count: int) -> None:
        self.status.browser_connected = count > 0
        if count > 0:
            self._log(f"Браузер с картой HoYoLAB подключён (вкладок: {count}).")
            self.ws.broadcast({"type": "tracker_state", "watching": self._watching})
            if self._watching and self.config.auto_localize_position:
                self.ws.broadcast({"type": "request_map_snapshot"})
        else:
            self.status.position_locked = False
            self._log("Соединение с картой HoYoLAB в браузере закрыто.")
        self._emit_status()

    def _handle_browser_message(self, data: Dict[str, Any]) -> None:
        msg_type = data.get("type")
        if msg_type == "chest_marked":
            pin_title = data.get("title") or "Сундук"
            self.status.total_marked += 1
            self._log(f"✓ Отмечено на карте HoYoLAB: {pin_title}")
            if self.on_marked:
                self.on_marked(f"{pin_title} отмечен!")
            self._emit_status()
        elif msg_type == "chest_unmarked":
            pin_title = data.get("title") or "Метка"
            self.status.total_marked = max(0, self.status.total_marked - 1)
            self._log(f"Отметка снята на карте HoYoLAB: {pin_title}")
            self._emit_status()
        elif msg_type == "mark_failed":
            reason = data.get("reason") or "рядом нет неотмеченных меток"
            self._log(f"Не удалось отметить на карте: {reason}")
        elif msg_type == "anchor_set":
            self.minimap_tracker.reset()
            self.status.position_locked = True
            ax = float(data.get("x") or 0)
            ay = float(data.get("y") or 0)
            with self._map_lock:
                if self._latest_map_css_size and ax > 0 and ay > 0:
                    cw, ch = self._latest_map_css_size
                    self._latest_norm_pos = (
                        max(0.05, min(0.95, ax / max(1.0, float(cw)))),
                        max(0.05, min(0.95, ay / max(1.0, float(ch)))),
                    )
                map_copy = self._latest_map_bgr
                nx, ny = self._latest_norm_pos
            if map_copy is not None and self.on_map_update:
                self.on_map_update(map_copy, nx, ny)
            self._log("Позиция игрока привязана на карте HoYoLAB.")
            self._emit_status()
        elif msg_type == "map_snapshot":
            img_b64 = data.get("image")
            vw = int(data.get("viewport_w") or 0)
            vh = int(data.get("viewport_h") or 0)
            decoded = decode_base64_image(img_b64) if isinstance(img_b64, str) else None
            if decoded is not None:
                with self._map_lock:
                    self._latest_map_bgr = decoded
                    self._latest_map_css_size = (vw, vh) if vw > 0 and vh > 0 else None
                    nx, ny = self._latest_norm_pos
                    self._last_localize_time = 0.0
                if self.on_map_update:
                    self.on_map_update(decoded, nx, ny)

    def _try_auto_localize(self, minimap_crop: Any, now: float) -> None:
        if not self.config.auto_localize_position or not self.status.browser_connected:
            return

        # Periodically ask the browser for a fresh map viewport snapshot
        if (now - self._last_snapshot_request) >= max(3.5, self.config.localize_interval_sec * 1.5):
            self._last_snapshot_request = now
            self.ws.broadcast({"type": "request_map_snapshot"})

        if (now - self._last_localize_time) < self.config.localize_interval_sec:
            return

        with self._map_lock:
            map_img = self._latest_map_bgr
            css_size = self._latest_map_css_size

        if map_img is None:
            return

        self._last_localize_time = now
        loc = self.localizer.locate(
            minimap_bgr=minimap_crop,
            map_viewport_bgr=map_img,
            viewport_css_size=css_size,
            now=now,
        )
        if loc is not None:
            was_locked = self.status.position_locked
            self.status.position_locked = True
            if css_size and css_size[0] > 0 and css_size[1] > 0:
                nx = max(0.05, min(0.95, loc.x / float(css_size[0])))
                ny = max(0.05, min(0.95, loc.y / float(css_size[1])))
                with self._map_lock:
                    self._latest_norm_pos = (nx, ny)
                if self.on_map_update:
                    self.on_map_update(map_img, nx, ny)
            self.ws.broadcast(loc.to_payload())
            if not was_locked:
                self._log(
                    f"Позиция на карте определена автоматически! (точность {int(loc.confidence * 100)}%)"
                )
                self._emit_status()

    def _watch_loop(self) -> None:
        capturer = ScreenCapturer(monitor_index=self.config.monitor_index)
        interval = 1.0 / max(1.0, float(self.config.capture_fps))
        frame_counter = 0
        fps_timer = time.time()

        was_in_genshin = False
        try:
            while not self._stop_thread.is_set():
                loop_start = time.time()
                frame, genshin_found, genshin_fg = capturer.grab_frame()

                if genshin_found != self.status.genshin_detected:
                    self.status.genshin_detected = genshin_found
                    if genshin_found:
                        self._log("Окно Genshin Impact найдено.")
                    self._emit_status()

                # When user Alt-Tabs out of Genshin to Yandex Browser, pause tracking cleanly
                if genshin_found and not genshin_fg:
                    if was_in_genshin:
                        self.minimap_tracker.reset()
                        was_in_genshin = False
                    self._stop_thread.wait(timeout=0.25)
                    continue

                was_in_genshin = genshin_fg

                if frame is not None:
                    if self.detector.ocr_available:
                        if self.config.auto_detect_chest:
                            prompt_crop = crop_normalized(frame, self.config.prompt_roi)
                            event = self.detector.process_roi(prompt_crop, now=loop_start)
                            if event is not None:
                                self._dispatch_chest_event(event)

                        if self.config.auto_detect_oculus and (frame_counter % 2 == 0):
                            pickup_crop = crop_normalized(frame, self.config.pickup_roi)
                            oculus_event = self.detector.process_pickup_roi(pickup_crop, now=loop_start)
                            if oculus_event is not None:
                                self._dispatch_chest_event(oculus_event)

                    if self.config.track_minimap or self.config.auto_localize_position:
                        minimap_crop = crop_normalized(frame, self.config.minimap_roi)

                        if self.config.track_minimap:
                            delta = self.minimap_tracker.update(minimap_crop, now=loop_start)
                            if delta is not None:
                                self.ws.broadcast(delta.to_payload())
                                if delta.teleported and self.config.auto_localize_position:
                                    self._last_localize_time = 0.0
                                    self.ws.broadcast({"type": "request_map_snapshot"})
                                elif not delta.teleported:
                                    # Keep local chest mini-map overlay scrolling smoothly in real time
                                    with self._map_lock:
                                        map_img = self._latest_map_bgr
                                        css_size = self._latest_map_css_size
                                        if map_img is not None and css_size and css_size[0] > 0 and css_size[1] > 0:
                                            nx = max(0.05, min(0.95, self._latest_norm_pos[0] + delta.dx / float(css_size[0])))
                                            ny = max(0.05, min(0.95, self._latest_norm_pos[1] + delta.dy / float(css_size[1])))
                                            self._latest_norm_pos = (nx, ny)
                                        else:
                                            map_img = None
                                            nx, ny = 0.5, 0.5
                                    if map_img is not None and self.on_map_update:
                                        self.on_map_update(map_img, nx, ny)

                        if self.config.auto_localize_position:
                            self._try_auto_localize(minimap_crop, now=loop_start)

                frame_counter += 1
                now = time.time()
                if now - fps_timer >= 2.0:
                    self.status.fps = round(frame_counter / (now - fps_timer), 1)
                    frame_counter = 0
                    fps_timer = now
                    self._emit_status()

                elapsed = time.time() - loop_start
                sleep_time = interval - elapsed
                if sleep_time > 0:
                    self._stop_thread.wait(timeout=sleep_time)
        finally:
            capturer.close()
