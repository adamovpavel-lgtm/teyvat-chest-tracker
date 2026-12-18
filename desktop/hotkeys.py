from __future__ import annotations

from typing import Callable, Optional

try:
    from pynput import keyboard
except ImportError:
    keyboard = None


class HotkeyManager:
    """Listens for global hotkeys and passive 'F' interaction key presses."""

    def __init__(
        self,
        hotkey_mark: str = "f8",
        hotkey_toggle: str = "f9",
        hotkey_undo: str = "f10",
        on_mark: Optional[Callable[[], None]] = None,
        on_toggle: Optional[Callable[[], None]] = None,
        on_undo: Optional[Callable[[], None]] = None,
        on_interact_f: Optional[Callable[[], None]] = None,
    ) -> None:
        self.hotkey_mark = hotkey_mark.lower()
        self.hotkey_toggle = hotkey_toggle.lower()
        self.hotkey_undo = hotkey_undo.lower()
        self.on_mark = on_mark
        self.on_toggle = on_toggle
        self.on_undo = on_undo
        self.on_interact_f = on_interact_f
        self._listener = None

    @staticmethod
    def _key_name(key) -> str:
        try:
            if hasattr(key, "char") and key.char:
                return str(key.char).lower()
            if hasattr(key, "name") and key.name:
                return str(key.name).lower()
        except Exception:
            pass
        return ""

    def _handle_press(self, key) -> None:
        name = self._key_name(key)
        if not name:
            return
        if name == self.hotkey_mark and self.on_mark:
            self.on_mark()
        elif name == self.hotkey_toggle and self.on_toggle:
            self.on_toggle()
        elif name == self.hotkey_undo and self.on_undo:
            self.on_undo()
        elif name in ("f", "а") and self.on_interact_f:
            # 'а' is Russian keyboard layout on the physical F key
            self.on_interact_f()

    def start(self) -> bool:
        if keyboard is None or self._listener is not None:
            return False
        self._listener = keyboard.Listener(on_press=self._handle_press)
        self._listener.daemon = True
        self._listener.start()
        return True

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
