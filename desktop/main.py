from __future__ import annotations

import ctypes
from pathlib import Path
import sys
import traceback

# Ensure workspace root is on sys.path when launched directly
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _show_fatal_error(err_text: str) -> None:
    log_path = Path.home() / ".teyvat_chest_tracker" / "error.log"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(err_text, encoding="utf-8")
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Ошибка запуска Teyvat Chest Tracker:\n\n{err_text[:600]}\n\nПолный лог: {log_path}",
                "Teyvat Chest Tracker — Ошибка",
                0x10,
            )
        except Exception:
            pass


def main() -> None:
    try:
        from desktop.gui import ChestTrackerApp

        app = ChestTrackerApp()
        app.run()
    except Exception:
        _show_fatal_error(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
