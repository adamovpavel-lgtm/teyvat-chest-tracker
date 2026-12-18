from __future__ import annotations

import datetime
import queue
import webbrowser
from typing import Optional

from desktop.config import AppConfig
from desktop.engine import TrackerEngine
from desktop.models import TrackerStatus
from desktop.overlay import ChestMiniMapOverlay

try:
    import customtkinter as ctk
    HAS_CTK = True
except ImportError:
    import tkinter as tk
    from tkinter import scrolledtext, ttk
    HAS_CTK = False


HOYOLAB_MAP_URL = "https://act.hoyolab.com/ys/app/interactive-map/index.html"


class ChestTrackerApp:
    """Modern Windows GUI for Teyvat Chest Tracker."""

    def __init__(self, config: Optional[AppConfig] = None) -> None:
        self.config = config or AppConfig.load()
        self._ui_queue: "queue.Queue[tuple]" = queue.Queue()

        self.engine = TrackerEngine(
            config=self.config,
            on_log=lambda msg: self._ui_queue.put(("log", msg)),
            on_status=lambda st: self._ui_queue.put(("status", st.to_dict())),
            on_map_update=lambda img, nx, ny: self._ui_queue.put(("map_update", (img, nx, ny))),
            on_marked=lambda label: self._ui_queue.put(("marked", label)),
        )

        if HAS_CTK:
            ctk.set_appearance_mode("dark")
            ctk.set_default_color_theme("blue")
            self.root = ctk.CTk()
            self._build_ctk_ui()
        else:
            self.root = tk.Tk()
            self._build_tk_fallback_ui()

        self.root.title("Teyvat Chest Tracker — Genshin Impact")
        self.root.geometry("560x730")
        self.root.minsize(500, 620)
        self.root.attributes("-topmost", bool(self.config.always_on_top))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Compact chest mini-map overlay placed right below Genshin's top-left minimap
        self.overlay = ChestMiniMapOverlay(self.root)
        if not self.config.show_minimap_overlay:
            self.overlay.hide()

        self.engine.start_services()
        self._poll_ui_queue()

    # ------------------------------------------------------------------
    # CustomTkinter UI
    # ------------------------------------------------------------------
    def _build_ctk_ui(self) -> None:
        self.root.configure(fg_color="#121622")

        # Header
        header = ctk.CTkFrame(self.root, fg_color="#1B2133", corner_radius=12)
        header.pack(fill="x", padx=16, pady=(14, 10))

        ctk.CTkLabel(
            header,
            text="Teyvat Chest Tracker",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color="#F0D28A",
        ).pack(anchor="w", padx=16, pady=(12, 2))

        ctk.CTkLabel(
            header,
            text="Безопасный трекер сундуков и окулов по экрану для карты HoYoLAB",
            font=ctk.CTkFont(size=12),
            text_color="#9AA5C2",
        ).pack(anchor="w", padx=16, pady=(0, 12))

        # Main Toggle Button
        self.btn_toggle = ctk.CTkButton(
            self.root,
            text="▶  Включить слежение (F9)",
            height=48,
            corner_radius=10,
            font=ctk.CTkFont(size=16, weight="bold"),
            fg_color="#2A9D66",
            hover_color="#238354",
            command=self.engine.toggle_watching,
        )
        self.btn_toggle.pack(fill="x", padx=16, pady=(2, 10))

        # Status Grid
        status_frame = ctk.CTkFrame(self.root, fg_color="#1B2133", corner_radius=12)
        status_frame.pack(fill="x", padx=16, pady=(0, 10))
        status_frame.grid_columnconfigure((0, 1), weight=1)

        self.lbl_genshin = self._make_status_card(status_frame, 0, 0, "Окно Genshin Impact", "Ожидание...")
        self.lbl_browser = self._make_status_card(status_frame, 0, 1, "Карта HoYoLAB", "Не подключена")
        self.lbl_pos = self._make_status_card(status_frame, 1, 0, "Автопозиция игрока", "Поиск...")
        self.lbl_count = self._make_status_card(status_frame, 1, 1, "Отмечено меток", "0")

        # Quick Actions
        actions = ctk.CTkFrame(self.root, fg_color="transparent")
        actions.pack(fill="x", padx=16, pady=(0, 10))
        actions.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkButton(
            actions,
            text="Отметить (F8)",
            height=36,
            fg_color="#2B3654",
            hover_color="#3A4870",
            command=self.engine.trigger_manual_mark,
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")

        ctk.CTkButton(
            actions,
            text="Отменить (F10)",
            height=36,
            fg_color="#2B3654",
            hover_color="#3A4870",
            command=self.engine.trigger_undo,
        ).grid(row=0, column=1, padx=3, sticky="ew")

        ctk.CTkButton(
            actions,
            text="Открыть карту",
            height=36,
            fg_color="#8C6D2E",
            hover_color="#A88439",
            command=lambda: webbrowser.open(HOYOLAB_MAP_URL),
        ).grid(row=0, column=2, padx=(6, 0), sticky="ew")

        # Settings Card
        settings = ctk.CTkFrame(self.root, fg_color="#1B2133", corner_radius=12)
        settings.pack(fill="x", padx=16, pady=(0, 10))

        self.var_auto_detect = ctk.BooleanVar(value=self.config.auto_detect_chest)
        self.var_auto_oculus = ctk.BooleanVar(value=self.config.auto_detect_oculus)
        self.var_auto_localize = ctk.BooleanVar(value=self.config.auto_localize_position)
        self.var_auto_mark = ctk.BooleanVar(value=self.config.auto_mark_in_browser)
        self.var_minimap = ctk.BooleanVar(value=self.config.track_minimap)
        self.var_overlay = ctk.BooleanVar(value=self.config.show_minimap_overlay)
        self.var_topmost = ctk.BooleanVar(value=self.config.always_on_top)

        ctk.CTkSwitch(
            settings,
            text="Авто-распознавание сундуков на экране",
            variable=self.var_auto_detect,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=(10, 4))

        ctk.CTkSwitch(
            settings,
            text="Авто-распознавание окулов (Криокул, Пирокул, Гидрокул и др.)",
            variable=self.var_auto_oculus,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=4)

        ctk.CTkSwitch(
            settings,
            text="Автоматически определять мою позицию на карте HoYoLAB",
            variable=self.var_auto_localize,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=4)

        ctk.CTkSwitch(
            settings,
            text="Сразу нажимать «Отметить» на карте HoYoLAB",
            variable=self.var_auto_mark,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=4)

        ctk.CTkSwitch(
            settings,
            text="Показывать карту сундуков под миникартой Genshin",
            variable=self.var_overlay,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=4)

        ctk.CTkSwitch(
            settings,
            text="Поверх всех окон",
            variable=self.var_topmost,
            command=self._save_settings,
        ).pack(anchor="w", padx=14, pady=(4, 8))

        # Minimap scale calibration slider
        scale_row = ctk.CTkFrame(settings, fg_color="transparent")
        scale_row.pack(fill="x", padx=14, pady=(0, 10))
        self.lbl_scale = ctk.CTkLabel(
            scale_row,
            text=f"Скорость маркера миникарты: {self.config.minimap_scale_factor:.2f}x",
            font=ctk.CTkFont(size=12),
            text_color="#B8C2DC",
        )
        self.lbl_scale.pack(anchor="w")
        self.slider_scale = ctk.CTkSlider(
            scale_row,
            from_=0.4,
            to=2.5,
            number_of_steps=42,
            command=self._on_scale_change,
        )
        self.slider_scale.set(self.config.minimap_scale_factor)
        self.slider_scale.pack(fill="x", pady=(4, 0))

        # Log Box
        log_frame = ctk.CTkFrame(self.root, fg_color="#1B2133", corner_radius=12)
        log_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        ctk.CTkLabel(
            log_frame,
            text="Журнал событий",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#D0D8EE",
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.txt_log = ctk.CTkTextbox(
            log_frame,
            fg_color="#0F131E",
            text_color="#D8E0F0",
            font=ctk.CTkFont(family="Consolas", size=12),
            corner_radius=8,
        )
        self.txt_log.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.txt_log.configure(state="disabled")

    def _make_status_card(self, parent, row: int, col: int, title: str, initial: str):
        card = ctk.CTkFrame(parent, fg_color="#131826", corner_radius=8)
        card.grid(row=row, column=col, padx=8, pady=6, sticky="ew")
        ctk.CTkLabel(
            card, text=title, font=ctk.CTkFont(size=11), text_color="#8995B5"
        ).pack(anchor="w", padx=10, pady=(6, 0))
        val = ctk.CTkLabel(
            card, text=initial, font=ctk.CTkFont(size=14, weight="bold"), text_color="#E4EAF8"
        )
        val.pack(anchor="w", padx=10, pady=(0, 6))
        return val

    # ------------------------------------------------------------------
    # Standard Tkinter Fallback UI
    # ------------------------------------------------------------------
    def _build_tk_fallback_ui(self) -> None:
        self.btn_toggle = tk.Button(
            self.root,
            text="Включить слежение (F9)",
            command=self.engine.toggle_watching,
            height=2,
        )
        self.btn_toggle.pack(fill="x", padx=12, pady=8)

        self.lbl_genshin = tk.Label(self.root, text="Genshin: Ожидание...")
        self.lbl_genshin.pack(anchor="w", padx=12)
        self.lbl_browser = tk.Label(self.root, text="Карта HoYoLAB: Не подключена")
        self.lbl_browser.pack(anchor="w", padx=12)
        self.lbl_pos = tk.Label(self.root, text="Автопозиция: Поиск...")
        self.lbl_pos.pack(anchor="w", padx=12)
        self.lbl_count = tk.Label(self.root, text="Отмечено: 0")
        self.lbl_count.pack(anchor="w", padx=12)

        btn_row = tk.Frame(self.root)
        btn_row.pack(fill="x", padx=12, pady=6)
        tk.Button(btn_row, text="Отметить (F8)", command=self.engine.trigger_manual_mark).pack(side="left", padx=4)
        tk.Button(btn_row, text="Отменить (F10)", command=self.engine.trigger_undo).pack(side="left", padx=4)
        tk.Button(btn_row, text="Открыть карту", command=lambda: webbrowser.open(HOYOLAB_MAP_URL)).pack(side="left", padx=4)

        self.var_auto_detect = tk.BooleanVar(value=self.config.auto_detect_chest)
        self.var_auto_oculus = tk.BooleanVar(value=self.config.auto_detect_oculus)
        self.var_auto_localize = tk.BooleanVar(value=self.config.auto_localize_position)
        self.var_auto_mark = tk.BooleanVar(value=self.config.auto_mark_in_browser)
        self.var_minimap = tk.BooleanVar(value=self.config.track_minimap)
        self.var_overlay = tk.BooleanVar(value=self.config.show_minimap_overlay)
        self.var_topmost = tk.BooleanVar(value=self.config.always_on_top)
        self.lbl_scale = None

        self.txt_log = scrolledtext.ScrolledText(self.root, state="disabled", height=16)
        self.txt_log.pack(fill="both", expand=True, padx=12, pady=8)

    # ------------------------------------------------------------------
    # Events & Updates
    # ------------------------------------------------------------------
    def _on_scale_change(self, val: float) -> None:
        scale = round(float(val), 2)
        self.config.minimap_scale_factor = scale
        self.engine.minimap_tracker.scale_factor = scale
        if self.lbl_scale is not None:
            self.lbl_scale.configure(text=f"Скорость маркера миникарты: {scale:.2f}x")
        self.config.save()

    def _save_settings(self) -> None:
        self.config.auto_detect_chest = bool(self.var_auto_detect.get())
        self.config.auto_detect_oculus = bool(self.var_auto_oculus.get())
        self.config.auto_localize_position = bool(self.var_auto_localize.get())
        self.config.auto_mark_in_browser = bool(self.var_auto_mark.get())
        self.config.track_minimap = bool(self.var_minimap.get())
        self.config.show_minimap_overlay = bool(self.var_overlay.get())
        self.config.always_on_top = bool(self.var_topmost.get())
        self.root.attributes("-topmost", self.config.always_on_top)
        if self.config.show_minimap_overlay:
            self.overlay.show()
        else:
            self.overlay.hide()
        self.config.save()

    def _append_log(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}\n"
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", line)
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _apply_status(self, st: dict) -> None:
        watching = bool(st.get("watching"))
        genshin = bool(st.get("genshin_detected"))
        browser = bool(st.get("browser_connected"))
        pos_locked = bool(st.get("position_locked"))
        total = int(st.get("total_marked", 0))
        fps = float(st.get("fps", 0.0))

        if HAS_CTK:
            if watching:
                self.btn_toggle.configure(
                    text=f"⏹  Остановить слежение (F9)  •  {fps:.1f} FPS",
                    fg_color="#C93B3B",
                    hover_color="#A82E2E",
                )
            else:
                self.btn_toggle.configure(
                    text="▶  Включить слежение (F9)",
                    fg_color="#2A9D66",
                    hover_color="#238354",
                )

            self.lbl_genshin.configure(
                text="Найдено" if genshin else "Экран (окно не найдено)",
                text_color="#4CE08A" if genshin else "#F5B041",
            )
            self.lbl_browser.configure(
                text="Подключена" if browser else "Ожидание расширения",
                text_color="#4CE08A" if browser else "#F5B041",
            )
            self.lbl_pos.configure(
                text="Найдена (авто)" if pos_locked else "Ожидание карты...",
                text_color="#4CE08A" if pos_locked else "#F5B041",
            )
            self.lbl_count.configure(text=str(total))
        else:
            self.btn_toggle.configure(text="Остановить слежение (F9)" if watching else "Включить слежение (F9)")
            self.lbl_genshin.configure(text=f"Genshin: {'Найдено' if genshin else 'Экран'}")
            self.lbl_browser.configure(text=f"Карта HoYoLAB: {'Подключена' if browser else 'Ожидание'}")
            self.lbl_pos.configure(text=f"Автопозиция: {'Найдена' if pos_locked else 'Поиск...'}")
            self.lbl_count.configure(text=f"Отмечено: {total}")

    def _poll_ui_queue(self) -> None:
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "status":
                    self._apply_status(payload)
                    if payload.get("watching"):
                        self.overlay.set_status_text("Слежение активно...")
                    else:
                        self.overlay.set_status_text("На паузе (нажмите F9)")
                elif kind == "map_update":
                    img, nx, ny = payload
                    self.overlay.update_map_crop(img, nx, ny)
                elif kind == "marked":
                    self.overlay.show_marked_notification(str(payload))
        except queue.Empty:
            pass
        self.root.after(100, self._poll_ui_queue)

    def _on_close(self) -> None:
        self.engine.shutdown()
        self.config.save()
        self.overlay.destroy()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
