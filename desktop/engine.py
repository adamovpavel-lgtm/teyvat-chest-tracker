from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Optional
import uuid

from desktop.capture import ScreenCapturer, crop_normalized
from desktop.chest_detector import ChestDetector
from desktop.config import AppConfig
from desktop.hotkeys import HotkeyManager
from desktop.minimap_tracker import MinimapTracker
from desktop.models import ChestEvent, ChestType, TrackerStatus
from desktop.ws_server import LocalWebSocketBridge


class TrackerEngine:
    """Coordinates screen watching, chest detection, minimap tracking, hotkeys, and WS bridge."""

    def __init__(
        self,
        config: AppConfig,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[TrackerStatus], None]] = None,
    ) -> None:
        self.config = config
        self.on_log = on_log
        self.on_status = on_status

        self.status = TrackerStatus()
        self._watching = False
        self._stop_thread = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self.detector = ChestDetector(
            cooldown_sec=config.chest_cooldown_sec,
            confirm_timeout_sec=config.prompt_confirm_timeout_sec,
        )
        self.status.ocr_available = self.detector.ocr_available

        self.minimap_tracker = MinimapTracker(scale_factor=config.minimap_scale_factor)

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
                f"Горячие клавиши активны: [{self.config.hotkey_mark.upper()}] отметить, "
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
        self.status.watching = True
        self.status.message = "Слежение включено — смотрю экран..."
        self._log("Слежение за экраном ВКЛЮЧЕНО.")
        self.ws.broadcast({"type": "tracker_state", "watching": True})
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
        """Manually mark the nearest chest (via hotkey or button)."""
        event = ChestEvent(
            event_id=uuid.uuid4().hex[:12],
            chest_type=ChestType.UNKNOWN,
            source="hotkey",
            confidence=1.0,
            raw_text="Ручная отметка",
        )
        self._dispatch_chest_event(event)

    def trigger_undo(self) -> None:
        """Ask the browser extension to unmark the last marked chest."""
        self.ws.broadcast({"type": "undo_last"})
        self._log("Отправлена команда отмены последней отметки в браузер.")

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
        self._log(
            f"Сундук обнаружен ({src_label}): {event.chest_type.display_ru}"
            + (f" [{event.raw_text}]" if event.raw_text and event.source == "auto" else "")
        )
        self._emit_status()

    def _handle_ws_connections(self, count: int) -> None:
        self.status.browser_connected = count > 0
        if count > 0:
            self._log(f"Браузер с картой HoYoLAB подключён (вкладок: {count}).")
            self.ws.broadcast({"type": "tracker_state", "watching": self._watching})
        else:
            self._log("Соединение с картой HoYoLAB в браузере закрыто.")
        self._emit_status()

    def _handle_browser_message(self, data: Dict[str, Any]) -> None:
        msg_type = data.get("type")
        if msg_type == "chest_marked":
            pin_title = data.get("title") or "Сундук"
            self.status.total_marked += 1
            self._log(f"Отмечено на карте HoYoLAB: {pin_title}")
            self._emit_status()
        elif msg_type == "chest_unmarked":
            pin_title = data.get("title") or "Сундук"
            self.status.total_marked = max(0, self.status.total_marked - 1)
            self._log(f"Отметка снята на карте HoYoLAB: {pin_title}")
            self._emit_status()
        elif msg_type == "mark_failed":
            reason = data.get("reason") or "рядом нет неотмеченных сундуков"
            self._log(f"Не удалось отметить на карте: {reason}")
        elif msg_type == "anchor_set":
            self.minimap_tracker.reset()
            self._log("Позиция игрока привязана на карте HoYoLAB.")

    def _watch_loop(self) -> None:
        capturer = ScreenCapturer(monitor_index=self.config.monitor_index)
        interval = 1.0 / max(1.0, float(self.config.capture_fps))
        frame_counter = 0
        fps_timer = time.time()

        try:
            while not self._stop_thread.is_set():
                loop_start = time.time()
                frame, genshin_found = capturer.grab_frame()

                if genshin_found != self.status.genshin_detected:
                    self.status.genshin_detected = genshin_found
                    if genshin_found:
                        self._log("Окно Genshin Impact найдено.")
                    self._emit_status()

                if frame is not None:
                    if self.config.auto_detect_chest and self.detector.ocr_available:
                        prompt_crop = crop_normalized(frame, self.config.prompt_roi)
                        event = self.detector.process_roi(prompt_crop, now=loop_start)
                        if event is not None:
                            self._dispatch_chest_event(event)

                    if self.config.track_minimap:
                        minimap_crop = crop_normalized(frame, self.config.minimap_roi)
                        delta = self.minimap_tracker.update(minimap_crop, now=loop_start)
                        if delta is not None:
                            self.ws.broadcast(delta.to_payload())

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
