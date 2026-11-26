"""Custom Cairo GTK4 widgets for steering wheel rotation, linear pedals, and 2D joystick."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gtk


class SteeringWheelView(Gtk.DrawingArea):
    """Renders the attached steering wheel PNG rotating smoothly in real time."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_width(270)
        self.set_content_height(270)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self._angle_deg: float = 0.0
        self._max_range: int = 900
        self._pixbuf: Optional[GdkPixbuf.Pixbuf] = None
        self._asset_path: Optional[Path] = None
        self.set_draw_func(self._on_draw)

    def set_image(self, path: Optional[Path]) -> None:
        if path == self._asset_path:
            return
        self._asset_path = path
        self._pixbuf = None
        if path and path.exists():
            try:
                self._pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(path))
            except Exception:
                self._pixbuf = None
        self.queue_draw()

    def set_angle(self, steering_norm: float, max_range: int) -> None:
        self._max_range = max(90, max_range)
        self._angle_deg = steering_norm * (self._max_range / 2.0)
        self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) * 0.44

        # Subtle motorsport gauge ring
        cr.set_line_width(4.0)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
        cr.arc(cx, cy, radius + 8, 0, math.tau)
        cr.stroke()

        # Active steering arc from 12 o'clock
        norm = max(-1.0, min(1.0, self._angle_deg / (self._max_range / 2.0)))
        start = -math.pi / 2.0
        end = start + norm * math.pi
        cr.set_line_width(4.5)
        cr.set_source_rgba(0.88, 0.11, 0.18, 0.95)
        if end >= start:
            cr.arc(cx, cy, radius + 8, start, end)
        else:
            cr.arc_negative(cx, cy, radius + 8, start, end)
        cr.stroke()

        # Top center tick
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.45)
        cr.set_line_width(2.0)
        cr.move_to(cx, cy - radius - 14)
        cr.line_to(cx, cy - radius - 2)
        cr.stroke()

        # Draw rotated wheel PNG or vector fallback
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(math.radians(self._angle_deg))

        if self._pixbuf is not None:
            pw = self._pixbuf.get_width()
            ph = self._pixbuf.get_height()
            scale = (radius * 1.92) / max(pw, ph)
            cr.scale(scale, scale)
            # Clip cleanly to a circle so rectangular backgrounds blend smoothly
            cr.arc(0, 0, max(pw, ph) * 0.48, 0, math.tau)
            cr.clip()
            Gdk.cairo_set_source_pixbuf(cr, self._pixbuf, -pw / 2.0, -ph / 2.0)
            cr.paint()
        else:
            # Clean motorsport vector wheel fallback
            cr.set_line_width(18.0)
            cr.set_source_rgba(0.22, 0.24, 0.29, 1.0)
            cr.arc(0, 0, radius * 0.78, 0, math.tau)
            cr.stroke()
            # Red 12 o'clock stripe
            cr.set_line_width(18.0)
            cr.set_source_rgba(0.88, 0.11, 0.18, 1.0)
            cr.arc(0, 0, radius * 0.78, -math.pi / 2 - 0.12, -math.pi / 2 + 0.12)
            cr.stroke()
            # Center spokes
            cr.set_line_width(12.0)
            cr.set_source_rgba(0.32, 0.35, 0.42, 1.0)
            cr.move_to(-radius * 0.72, 0)
            cr.line_to(radius * 0.72, 0)
            cr.move_to(0, 0)
            cr.line_to(0, radius * 0.72)
            cr.stroke()

        cr.restore()

        # Degree badge at bottom
        deg_text = f"{self._angle_deg:+.1f}°"
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(14.0)
        ext = cr.text_extents(deg_text)
        bx = cx - (ext.width + 20) / 2.0
        by = h - 28
        cr.set_source_rgba(0.08, 0.09, 0.12, 0.88)
        cr.rectangle(bx, by, ext.width + 20, 22)
        cr.fill()
        cr.set_source_rgba(0.95, 0.96, 0.98, 1.0)
        cr.move_to(cx - ext.width / 2.0, by + 16)
        cr.show_text(deg_text)


class PedalBarView(Gtk.DrawingArea):
    """Smooth vertical linear pedal meters (Accelerator, Brake, Clutch)."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_width(200)
        self.set_content_height(220)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self._accel = 0.0
        self._brake = 0.0
        self._clutch = 0.0
        self._two_pedal = True
        self.set_draw_func(self._on_draw)

    def set_two_pedal(self, enabled: bool) -> None:
        self._two_pedal = enabled
        self.queue_draw()

    def set_values(self, accel: float, brake: float, clutch: float) -> None:
        self._accel = max(0.0, min(1.0, accel))
        self._brake = max(0.0, min(1.0, brake))
        self._clutch = max(0.0, min(1.0, clutch))
        self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        if self._two_pedal:
            bars = [
                ("BRAKE", self._brake, (0.88, 0.13, 0.20)),
                ("GAS", self._accel, (0.16, 0.78, 0.42)),
            ]
        else:
            bars = [
                ("CLUTCH", self._clutch, (0.20, 0.56, 0.95)),
                ("BRAKE", self._brake, (0.88, 0.13, 0.20)),
                ("GAS", self._accel, (0.16, 0.78, 0.42)),
            ]
        pad_x = 14.0
        top_y = 26.0
        bot_y = h - 28.0
        bar_h = max(40.0, bot_y - top_y)
        col_w = (w - pad_x * 2) / len(bars)
        bar_w = min(42.0, col_w * 0.58)

        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)

        for i, (label, val, color) in enumerate(bars):
            cx = pad_x + col_w * i + col_w / 2.0
            bx = cx - bar_w / 2.0

            # Percentage above bar
            pct_txt = f"{val * 100:.0f}%"
            cr.set_font_size(11.5)
            ext = cr.text_extents(pct_txt)
            cr.set_source_rgba(0.88, 0.90, 0.94, 0.95)
            cr.move_to(cx - ext.width / 2.0, 16)
            cr.show_text(pct_txt)

            # Background track
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.08)
            cr.rectangle(bx, top_y, bar_w, bar_h)
            cr.fill()

            # Fill from bottom
            fill_h = bar_h * val
            if fill_h > 0.5:
                cr.set_source_rgba(color[0], color[1], color[2], 0.95)
                cr.rectangle(bx, bot_y - fill_h, bar_w, fill_h)
                cr.fill()

            # Subtle border
            cr.set_line_width(1.0)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.16)
            cr.rectangle(bx, top_y, bar_w, bar_h)
            cr.stroke()

            # Label below
            cr.set_font_size(10.5)
            ext2 = cr.text_extents(label)
            cr.set_source_rgba(0.68, 0.72, 0.78, 0.95)
            cr.move_to(cx - ext2.width / 2.0, h - 8)
            cr.show_text(label)


class JoystickView(Gtk.DrawingArea):
    """Live 2D analog stick crosshair + FunkySwitch 4-way D-pad visualizer."""

    def __init__(self) -> None:
        super().__init__()
        self.set_content_width(210)
        self.set_content_height(145)
        self.set_hexpand(True)
        self._jx = 0.0
        self._jy = 0.0
        self._hx = 0
        self._hy = 0
        self._funky_press = False
        self.set_draw_func(self._on_draw)

    def set_values(self, jx: float, jy: float, hx: int, hy: int, funky_press: bool = False) -> None:
        self._jx = max(-1.0, min(1.0, jx))
        self._jy = max(-1.0, min(1.0, jy))
        self._hx = hx
        self._hy = hy
        self._funky_press = funky_press
        self.queue_draw()

    def _on_draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(10.5)

        # Left half: Analog Joystick
        cx1, cy1 = w * 0.28, h * 0.54
        r = min(w * 0.21, h * 0.34)
        cr.set_source_rgba(0.70, 0.74, 0.80, 0.95)
        t1 = "ANALOG STICK"
        e1 = cr.text_extents(t1)
        cr.move_to(cx1 - e1.width / 2.0, 16)
        cr.show_text(t1)

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.06)
        cr.arc(cx1, cy1, r, 0, math.tau)
        cr.fill()
        cr.set_line_width(1.2)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.20)
        cr.arc(cx1, cy1, r, 0, math.tau)
        cr.stroke()

        # Crosshair lines
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.14)
        cr.move_to(cx1 - r, cy1)
        cr.line_to(cx1 + r, cy1)
        cr.move_to(cx1, cy1 - r)
        cr.line_to(cx1, cy1 + r)
        cr.stroke()

        # Dot
        dx = cx1 + self._jx * (r - 6)
        dy = cy1 + self._jy * (r - 6)
        cr.set_source_rgba(0.88, 0.13, 0.20, 1.0)
        cr.arc(dx, dy, 6.5, 0, math.tau)
        cr.fill()

        # Right half: FunkySwitch D-pad
        cx2, cy2 = w * 0.74, h * 0.54
        t2 = "FUNKYSWITCH"
        e2 = cr.text_extents(t2)
        cr.set_source_rgba(0.70, 0.74, 0.80, 0.95)
        cr.move_to(cx2 - e2.width / 2.0, 16)
        cr.show_text(t2)

        arm = min(w * 0.16, h * 0.26)
        bw = 18.0
        dirs = [
            (0, -1, self._hy < 0),
            (0, 1, self._hy > 0),
            (-1, 0, self._hx < 0),
            (1, 0, self._hx > 0),
        ]
        for ox, oy, active in dirs:
            if active:
                cr.set_source_rgba(0.88, 0.13, 0.20, 0.95)
            else:
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.12)
            rx = cx2 + ox * (arm * 0.75) - bw / 2.0
            ry = cy2 + oy * (arm * 0.75) - bw / 2.0
            cr.rectangle(rx, ry, bw, bw)
            cr.fill()

        if self._funky_press:
            cr.set_source_rgba(0.88, 0.13, 0.20, 1.0)
        else:
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.22)
        cr.arc(cx2, cy2, 7.5, 0, math.tau)
        cr.fill()
