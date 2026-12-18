from __future__ import annotations

import tkinter as tk
from typing import Optional

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    Image = None
    ImageDraw = None
    ImageTk = None

try:
    import cv2
except ImportError:
    cv2 = None


class ChestMiniMapOverlay:
    """Always-on-top compact map overlay placed directly below Genshin's top-left minimap.

    Displays:
    - Live cropped HoYoLAB map around the player's position (with chests & oculi pins)
    - Bright '✓ Сундук отмечен!' / '✓ Криокул отмечен!' notification banner
    """

    MAP_SIZE = 230

    def __init__(self, parent: tk.Misc) -> None:
        self.parent = parent
        self.win = tk.Toplevel(parent)
        self.win.title("Teyvat MiniMap")
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-alpha", 0.92)
        except Exception:
            pass
        self.win.configure(bg="#141824")

        # Position right below Genshin's top-left minimap (~24% screen height)
        screen_h = self.win.winfo_screenheight() or 1080
        start_x = 22
        start_y = int(screen_h * 0.255)
        self.win.geometry(f"{self.MAP_SIZE + 8}x{self.MAP_SIZE + 58}+{start_x}+{start_y}")

        # Outer golden border frame
        border = tk.Frame(self.win, bg="#D4AF37", padx=2, pady=2)
        border.pack(fill="both", expand=True)

        inner = tk.Frame(border, bg="#141824")
        inner.pack(fill="both", expand=True)

        # Compact draggable header
        self.header = tk.Frame(inner, bg="#1B2236", height=22)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)

        self.lbl_title = tk.Label(
            self.header,
            text="🗺 Карта сундуков",
            bg="#1B2236",
            fg="#F0D28A",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_title.pack(side="left", padx=6)

        self.lbl_drag = tk.Label(
            self.header,
            text="✥",
            bg="#1B2236",
            fg="#7E8AA8",
            font=("Segoe UI", 9),
        )
        self.lbl_drag.pack(side="right", padx=6)

        # Map canvas area
        self.canvas = tk.Canvas(
            inner,
            width=self.MAP_SIZE,
            height=self.MAP_SIZE,
            bg="#0E121D",
            highlightthickness=0,
        )
        self.canvas.pack(padx=2, pady=2)
        self._photo = None
        self._draw_placeholder("Откройте карту HoYoLAB\nи нажмите F9")

        # Status / "Сундук отмечен!" notification banner at the bottom
        self.banner_frame = tk.Frame(inner, bg="#1B2236", height=28)
        self.banner_frame.pack(fill="x", side="bottom")
        self.banner_frame.pack_propagate(False)

        self.lbl_banner = tk.Label(
            self.banner_frame,
            text="Ожидание сундуков...",
            bg="#1B2236",
            fg="#B8C4E0",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_banner.pack(expand=True, fill="both")

        self._banner_reset_job: Optional[str] = None

        # Make header & map draggable so user can adjust placement
        self._drag_x = 0
        self._drag_y = 0
        for widget in (self.header, self.lbl_title, self.lbl_drag):
            widget.bind("<Button-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)

    def _start_drag(self, event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event) -> None:
        x = self.win.winfo_x() + (event.x - self._drag_x)
        y = self.win.winfo_y() + (event.y - self._drag_y)
        self.win.geometry(f"+{x}+{y}")

    def show(self) -> None:
        self.win.deiconify()
        self.win.attributes("-topmost", True)

    def hide(self) -> None:
        self.win.withdraw()

    def destroy(self) -> None:
        try:
            self.win.destroy()
        except Exception:
            pass

    def _draw_placeholder(self, text: str) -> None:
        self.canvas.delete("all")
        cx = self.MAP_SIZE // 2
        cy = self.MAP_SIZE // 2
        self.canvas.create_oval(cx - 80, cy - 80, cx + 80, cy + 80, outline="#283352", width=1)
        self.canvas.create_line(cx - 12, cy, cx + 12, cy, fill="#38BDF8", width=2)
        self.canvas.create_line(cx, cy - 12, cx, cy + 12, fill="#38BDF8", width=2)
        self.canvas.create_text(
            cx,
            cy + 42,
            text=text,
            fill="#8E9BB8",
            font=("Segoe UI", 9),
            justify="center",
        )

    def update_map_crop(self, map_bgr, center_norm_x: float = 0.5, center_norm_y: float = 0.5) -> None:
        """Render a cropped square of the live HoYoLAB map (with chest/oculus pins) centered on player."""
        if map_bgr is None or Image is None or ImageTk is None or cv2 is None:
            return
        try:
            h, w = map_bgr.shape[:2]
            if w < 60 or h < 60:
                return

            # Crop a ~380px region around the player's position on the HoYoLAB viewport
            half = max(90, min(w, h) // 3)
            cx = int(max(half, min(w - half, round(center_norm_x * w))))
            cy = int(max(half, min(h - half, round(center_norm_y * h))))

            x1 = max(0, cx - half)
            y1 = max(0, cy - half)
            x2 = min(w, cx + half)
            y2 = min(h, cy + half)
            crop = map_bgr[y1:y2, x1:x2]
            if crop.size == 0:
                return

            rgb = cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb).resize(
                (self.MAP_SIZE, self.MAP_SIZE), Image.Resampling.BILINEAR
            )

            # Draw player crosshair in the center of the overlay map
            draw = ImageDraw.Draw(pil_img)
            mid = self.MAP_SIZE // 2
            draw.ellipse((mid - 7, mid - 7, mid + 7, mid + 7), fill=(56, 189, 248), outline=(255, 255, 255), width=2)

            self._photo = ImageTk.PhotoImage(pil_img)
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
        except Exception:
            pass

    def show_marked_notification(self, label: str = "Сундук отмечен!") -> None:
        """Flash a bright green '✓ Сундук отмечен!' banner right on the overlay."""
        if self._banner_reset_job is not None:
            try:
                self.win.after_cancel(self._banner_reset_job)
            except Exception:
                pass
            self._banner_reset_job = None

        text = f"✓ {label}"
        self.banner_frame.configure(bg="#1E8449")
        self.lbl_banner.configure(text=text, bg="#1E8449", fg="#FFFFFF")
        self._banner_reset_job = self.win.after(4000, self._reset_banner)

    def set_status_text(self, text: str) -> None:
        if self._banner_reset_job is None:
            self.banner_frame.configure(bg="#1B2236")
            self.lbl_banner.configure(text=text, bg="#1B2236", fg="#B8C4E0")

    def _reset_banner(self) -> None:
        self._banner_reset_job = None
        self.banner_frame.configure(bg="#1B2236")
        self.lbl_banner.configure(text="Слежение активно...", bg="#1B2236", fg="#B8C4E0")
