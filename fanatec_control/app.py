"""Main GTK4 + Libadwaita application for Fanatec Control Linux."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Dict, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gtk

from .hardware import TUNING_SPECS, FanatecHardware
from .input_monitor import InputMonitor
from .profiles import ProfileManager
from .widgets import JoystickView, PedalBarView, SteeringWheelView

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

CUSTOM_CSS = """
window, .background {
    background-color: #111317;
    color: #eef1f6;
}
.sidebar-box {
    background-color: #161920;
    border-right: 1px solid rgba(255, 255, 255, 0.07);
}
.brand-title {
    font-size: 16px;
    font-weight: 800;
    letter-spacing: 0.8px;
    color: #ffffff;
}
.brand-accent {
    color: #e11d2e;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1.4px;
}
.nav-row {
    border-radius: 8px;
    margin: 2px 8px;
    padding: 8px 12px;
}
.nav-row:selected {
    background-color: rgba(225, 29, 46, 0.22);
    border-left: 3px solid #e11d2e;
}
.panel-card {
    background-color: #181b22;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 14px;
}
.panel-card-active {
    background-color: #1b1f28;
    border: 2px solid #e11d2e;
    border-radius: 12px;
    padding: 14px;
}
.card-title {
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.9px;
    color: #9aa3b2;
}
.hero-title {
    font-size: 18px;
    font-weight: 800;
    color: #ffffff;
}
.badge-ok {
    background-color: rgba(34, 197, 94, 0.18);
    color: #4ade80;
    border: 1px solid rgba(74, 222, 128, 0.35);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}
.badge-warn {
    background-color: rgba(245, 158, 11, 0.18);
    color: #fbbf24;
    border: 1px solid rgba(251, 191, 36, 0.35);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}
.badge-active {
    background-color: #e11d2e;
    color: #ffffff;
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 800;
}
.btn-pill {
    background-color: rgba(255, 255, 255, 0.06);
    color: #8b94a5;
    border-radius: 6px;
    padding: 3px 6px;
    font-size: 11px;
    font-weight: 700;
    min-width: 28px;
}
.btn-pill-on {
    background-color: #e11d2e;
    color: #ffffff;
    border-radius: 6px;
    padding: 3px 6px;
    font-size: 11px;
    font-weight: 800;
    min-width: 28px;
}
.last-btn-label {
    background-color: rgba(225, 29, 46, 0.14);
    border: 1px solid rgba(225, 29, 46, 0.40);
    border-radius: 8px;
    padding: 6px 12px;
    font-weight: 700;
    color: #f8fafc;
}
.accent-btn {
    background-color: #e11d2e;
    color: #ffffff;
    font-weight: 700;
}
.accent-btn:hover {
    background-color: #f42c3d;
}
"""


def _load_picture(filename: str, max_w: int = 180, max_h: int = 140) -> Gtk.Widget:
    path = ASSETS_DIR / filename
    if path.exists():
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), max_w, max_h, True)
            pic = Gtk.Picture.new_for_pixbuf(pb)
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_size_request(max_w, max_h)
            return pic
        except Exception:
            pass
    lbl = Gtk.Label(label=f"[{filename}]")
    lbl.add_css_class("dim-label")
    lbl.set_size_request(max_w, max_h)
    return lbl


class FanatecControlWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Fanatec Control Linux")
        self.set_default_size(1160, 760)

        self.hw = FanatecHardware()
        self.monitor = InputMonitor()
        self.profiles = ProfileManager()
        self._last_rim_sig = ""
        self._last_event_path = ""
        self._tuning_scales: Dict[str, Gtk.Scale] = {}
        self._tuning_val_labels: Dict[str, Gtk.Label] = {}
        self._suppress_tuning_cb = False
        self._btn_pills: Dict[int, Gtk.Label] = {}
        self._garage_cards: Dict[str, tuple[Gtk.Box, Gtk.Label]] = {}
        self._slot_buttons: Dict[int, Gtk.ToggleButton] = {}

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._toast_overlay.set_child(root)

        # Left sidebar
        sidebar = self._build_sidebar()
        root.append(sidebar)

        # Right content area
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.set_hexpand(True)
        right.set_vexpand(True)
        root.append(right)

        # Headerbar
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(True)
        self._header_title = Adw.WindowTitle(
            title="Fanatec Control Linux",
            subtitle=self.hw.info.base_name,
        )
        header.set_title_widget(self._header_title)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Rescan Fanatec hardware")
        refresh_btn.connect("clicked", lambda *_: self._rescan_hardware(show_toast=True))
        header.pack_end(refresh_btn)
        right.append(header)

        # Permission banner (shown when ftec_tuning is read-only)
        self._perm_banner = Adw.Banner(
            title="Tuning sliders are read-only — authorize once to enable live tuning & RGB LED control"
        )
        self._perm_banner.set_button_label("Enable Permissions")
        self._perm_banner.connect("button-clicked", self._on_enable_permissions)
        right.append(self._perm_banner)

        # Compatibility mode banner
        self._compat_banner = Adw.Banner(
            title="Wheelbase is in Yellow (Compatibility) Mode — tap the power button to switch to Red (PC Mode) for full tuning menu"
        )
        right.append(self._compat_banner)

        # Main Stack
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        right.append(self._stack)

        self._stack.add_named(self._build_overview_page(), "overview")
        self._stack.add_named(self._build_tuning_page(), "tuning")
        self._stack.add_named(self._build_ffb_page(), "ffb")
        self._stack.add_named(self._build_profiles_page(), "profiles")
        self._stack.add_named(self._build_garage_page(), "garage")

        # Connect hardware & timers
        self._rescan_hardware(show_toast=False)
        GLib.timeout_add(33, self._poll_inputs)      # ~30 FPS live input UI
        GLib.timeout_add(1200, self._poll_hotswap)   # Hot-swap wheel detection

        self.connect("close-request", self._on_close)

    def _toast(self, msg: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast(title=msg, timeout=3))

    def _on_close(self, *_args) -> bool:
        self.monitor.stop()
        return False

    # ------------------------------------------------------------------
    # Sidebar
    # ------------------------------------------------------------------
    def _build_sidebar(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("sidebar-box")
        box.set_size_request(220, -1)

        brand = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        brand.set_margin_top(18)
        brand.set_margin_bottom(14)
        brand.set_margin_start(16)
        brand.set_margin_end(16)
        t = Gtk.Label(label="FANATEC", xalign=0)
        t.add_css_class("brand-title")
        s = Gtk.Label(label="LINUX CONTROL PANEL", xalign=0)
        s.add_css_class("brand-accent")
        brand.append(t)
        brand.append(s)
        box.append(brand)

        nav = Gtk.ListBox()
        nav.set_selection_mode(Gtk.SelectionMode.SINGLE)
        nav.add_css_class("navigation-sidebar")

        items = [
            ("overview", "input-gaming-symbolic", "Overview & Inputs"),
            ("tuning", "preferences-system-symbolic", "Tuning Menu"),
            ("ffb", "audio-speakers-symbolic", "FFB & LEDs"),
            ("profiles", "document-save-symbolic", "Game Profiles"),
            ("garage", "emblem-favorite-symbolic", "My Garage (Wheels)"),
        ]
        for page_id, icon_name, label in items:
            row = Gtk.ListBoxRow()
            row.add_css_class("nav-row")
            row._page_id = page_id  # type: ignore[attr-defined]
            rbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            rbox.append(Gtk.Image.new_from_icon_name(icon_name))
            rbox.append(Gtk.Label(label=label, xalign=0))
            row.set_child(rbox)
            nav.append(row)

        nav.select_row(nav.get_row_at_index(0))
        nav.connect("row-selected", self._on_nav_selected)
        box.append(nav)

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        box.append(spacer)

        # Mini hardware status footer in sidebar
        foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        foot.set_margin_start(14)
        foot.set_margin_end(14)
        foot.set_margin_bottom(14)
        self._side_base = Gtk.Label(label="Wheelbase: —", xalign=0, ellipsize=3)
        self._side_base.add_css_class("dim-label")
        self._side_rim = Gtk.Label(label="Rim: —", xalign=0, ellipsize=3)
        self._side_rim.add_css_class("dim-label")
        foot.append(self._side_base)
        foot.append(self._side_rim)
        box.append(foot)
        return box

    def _on_nav_selected(self, _lb: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is not None:
            self._stack.set_visible_child_name(row._page_id)  # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # Page 1: Overview & Live Inputs
    # ------------------------------------------------------------------
    def _build_overview_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(18)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        scroll.set_child(outer)

        # Hero status bar
        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero.add_css_class("panel-card")
        h_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        h_left.set_hexpand(True)
        self._hero_rim_lbl = Gtk.Label(label="Detecting wheel...", xalign=0)
        self._hero_rim_lbl.add_css_class("hero-title")
        self._hero_sub_lbl = Gtk.Label(label="Wheelbase: —", xalign=0)
        self._hero_sub_lbl.add_css_class("dim-label")
        h_left.append(self._hero_rim_lbl)
        h_left.append(self._hero_sub_lbl)
        hero.append(h_left)

        self._mode_badge = Gtk.Label(label="OFFLINE")
        self._mode_badge.add_css_class("badge-warn")
        self._mode_badge.set_valign(Gtk.Align.CENTER)
        hero.append(self._mode_badge)
        outer.append(hero)

        # Middle row: Steering Wheel | Linear Pedals | Joystick & D-Pad
        mid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        mid.set_homogeneous(False)
        outer.append(mid)

        # Steering card
        steer_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        steer_card.add_css_class("panel-card")
        steer_card.set_hexpand(True)
        st_lbl = Gtk.Label(label="STEERING ROTATION (LIVE)", xalign=0)
        st_lbl.add_css_class("card-title")
        steer_card.append(st_lbl)

        self._wheel_view = SteeringWheelView()
        steer_card.append(self._wheel_view)

        # Quick rotation preset buttons
        qrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        qrow.set_halign(Gtk.Align.CENTER)
        for deg in (360, 540, 900, 1080):
            b = Gtk.Button(label=f"{deg}°")
            b.connect("clicked", lambda _w, d=deg: self._quick_set_sen(d))
            qrow.append(b)
        steer_card.append(qrow)
        mid.append(steer_card)

        # Pedals card
        ped_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ped_card.add_css_class("panel-card")
        ped_card.set_size_request(240, -1)
        p_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        p_lbl = Gtk.Label(label="LINEAR PEDALS (16-BIT)", xalign=0)
        p_lbl.add_css_class("card-title")
        p_lbl.set_hexpand(True)
        p_hdr.append(p_lbl)
        self._two_pedal_btn = Gtk.ToggleButton(label="2-Pedal")
        self._two_pedal_btn.set_active(True)
        self._two_pedal_btn.connect("toggled", self._on_two_pedal_toggled)
        p_hdr.append(self._two_pedal_btn)
        ped_card.append(p_hdr)
        self._pedal_view = PedalBarView()
        ped_card.append(self._pedal_view)
        self._pedal_raw_lbl = Gtk.Label(label="Brake: 0%  •  Gas: 0%", xalign=0.5)
        self._pedal_raw_lbl.add_css_class("dim-label")
        ped_card.append(self._pedal_raw_lbl)
        mid.append(ped_card)

        # Analog Joystick + FunkySwitch card
        joy_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        joy_card.add_css_class("panel-card")
        joy_card.set_size_request(255, -1)
        j_lbl = Gtk.Label(label="JOYSTICK & FUNKYSWITCH", xalign=0)
        j_lbl.add_css_class("card-title")
        joy_card.append(j_lbl)
        self._joy_view = JoystickView()
        joy_card.append(self._joy_view)
        tip = Gtk.Label(
            label="Formula V2 tip: set MPS to ENC or PULSE in wheel menu for rotary dials.",
            wrap=True,
            xalign=0,
        )
        tip.add_css_class("dim-label")
        joy_card.append(tip)
        mid.append(joy_card)

        # Buttons & Rotary Dials card
        btn_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        btn_card.add_css_class("panel-card")
        top_b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        b_lbl = Gtk.Label(label="BUTTONS, PADDLES & ROTARY DIALS (LIVE)", xalign=0)
        b_lbl.add_css_class("card-title")
        b_lbl.set_hexpand(True)
        top_b.append(b_lbl)
        self._last_btn_lbl = Gtk.Label(label="Press any button, paddle, or rotary dial...")
        self._last_btn_lbl.add_css_class("last-btn-label")
        top_b.append(self._last_btn_lbl)
        btn_card.append(top_b)

        self._btn_flow = Gtk.FlowBox()
        self._btn_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._btn_flow.set_max_children_per_line(18)
        self._btn_flow.set_min_children_per_line(12)
        self._btn_flow.set_column_spacing(4)
        self._btn_flow.set_row_spacing(4)
        btn_card.append(self._btn_flow)

        self._recent_lbl = Gtk.Label(label="Recent inputs: —", xalign=0, wrap=True)
        self._recent_lbl.add_css_class("dim-label")
        btn_card.append(self._recent_lbl)
        outer.append(btn_card)

        return scroll

    # ------------------------------------------------------------------
    # Page 2: Fanatec Tuning Menu
    # ------------------------------------------------------------------
    def _build_tuning_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(18)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        scroll.set_child(outer)

        # Slot selector + actions bar
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.add_css_class("panel-card")
        sl_lbl = Gtk.Label(label="HARDWARE SETUP SLOT:")
        sl_lbl.add_css_class("card-title")
        bar.append(sl_lbl)

        slot_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        slot_box.add_css_class("linked")
        first_btn: Optional[Gtk.ToggleButton] = None
        for s in range(1, 6):
            tb = Gtk.ToggleButton(label=f"S_{s}")
            if first_btn is not None:
                tb.set_group(first_btn)
            else:
                first_btn = tb
            tb.connect("toggled", self._on_slot_toggled, s)
            self._slot_buttons[s] = tb
            slot_box.append(tb)
        bar.append(slot_box)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bar.append(spacer)

        # FFS toggle (Linear vs Peak)
        self._ffs_btn = Gtk.ToggleButton(label="FFS: Linear")
        self._ffs_btn.connect("toggled", self._on_ffs_toggled)
        bar.append(self._ffs_btn)

        center_btn = Gtk.Button(label="Calibrate Center")
        center_btn.connect("clicked", self._on_center_clicked)
        bar.append(center_btn)

        reset_btn = Gtk.Button(label="Reset Slot")
        reset_btn.add_css_class("destructive-action")
        reset_btn.connect("clicked", self._on_reset_clicked)
        bar.append(reset_btn)
        outer.append(bar)

        # Tuning sliders card
        sliders_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sliders_card.add_css_class("panel-card")
        for key, title, desc, lo, hi, step, unit in TUNING_SPECS:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            lbl_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            lbl_box.set_size_request(255, -1)
            t = Gtk.Label(label=title, xalign=0)
            d = Gtk.Label(label=desc, xalign=0, wrap=True)
            d.add_css_class("dim-label")
            lbl_box.append(t)
            lbl_box.append(d)
            row.append(lbl_box)

            adj = Gtk.Adjustment(value=lo, lower=lo, upper=hi, step_increment=step, page_increment=step * 5)
            scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
            scale.set_draw_value(False)
            scale.set_hexpand(True)
            scale.set_valign(Gtk.Align.CENTER)
            scale.connect("value-changed", self._on_tuning_slider_changed, key, step, unit)
            row.append(scale)

            val_lbl = Gtk.Label(label="—", xalign=1)
            val_lbl.set_size_request(72, -1)
            row.append(val_lbl)

            self._tuning_scales[key] = scale
            self._tuning_val_labels[key] = val_lbl
            sliders_card.append(row)

        outer.append(sliders_card)
        return scroll

    def _format_tuning_val(self, key: str, val: int, unit: str) -> str:
        if key == "SEN" and val >= 2520:
            return "AUTO"
        if key == "BLI" and val >= 101:
            return "OFF"
        return f"{val}{unit}"

    def _load_tuning_into_ui(self) -> None:
        self._suppress_tuning_cb = True
        try:
            vals = self.hw.read_all_tuning()
            slot = vals.get("SLOT")
            if slot in self._slot_buttons:
                self._slot_buttons[slot].set_active(True)
            ffs = vals.get("FFS")
            if ffs is not None:
                self._ffs_btn.set_active(ffs == 1)
                self._ffs_btn.set_label("FFS: Linear" if ffs == 1 else "FFS: Peak")
            for key, _title, _desc, lo, hi, _step, unit in TUNING_SPECS:
                scale = self._tuning_scales[key]
                lbl = self._tuning_val_labels[key]
                if key in vals:
                    v = max(lo, min(hi, vals[key]))
                    scale.set_sensitive(True)
                    scale.set_value(v)
                    lbl.set_label(self._format_tuning_val(key, v, unit))
                else:
                    scale.set_sensitive(False)
                    lbl.set_label("N/A")
        finally:
            self._suppress_tuning_cb = False

    def _on_tuning_slider_changed(self, scale: Gtk.Scale, key: str, step: int, unit: str) -> None:
        raw = int(round(scale.get_value() / step) * step)
        self._tuning_val_labels[key].set_label(self._format_tuning_val(key, raw, unit))
        if self._suppress_tuning_cb:
            return
        ok, msg = self.hw.write_tuning(key, raw)
        if not ok:
            self._toast(msg)

    def _quick_set_sen(self, deg: int) -> None:
        ok, msg = self.hw.write_tuning("SEN", deg)
        if ok:
            self._toast(f"Steering rotation set to {deg}°")
            self._load_tuning_into_ui()
        else:
            self._toast(msg)

    def _on_slot_toggled(self, btn: Gtk.ToggleButton, slot: int) -> None:
        if self._suppress_tuning_cb or not btn.get_active():
            return
        ok, msg = self.hw.write_tuning("SLOT", slot)
        if ok:
            self._toast(f"Switched to Hardware Slot S_{slot}")
            GLib.timeout_add(150, lambda: (self._load_tuning_into_ui(), False)[1])
        else:
            self._toast(msg)

    def _on_ffs_toggled(self, btn: Gtk.ToggleButton) -> None:
        is_lin = btn.get_active()
        btn.set_label("FFS: Linear" if is_lin else "FFS: Peak")
        if self._suppress_tuning_cb:
            return
        ok, msg = self.hw.write_tuning("FFS", 1 if is_lin else 0)
        if not ok:
            self._toast(msg)

    def _on_center_clicked(self, *_args) -> None:
        ok, msg = self.hw.trigger_action("CENTER")
        self._toast("Wheel center calibrated!" if ok else msg)

    def _on_reset_clicked(self, *_args) -> None:
        ok, msg = self.hw.trigger_action("RESET")
        if ok:
            self._toast("Current tuning slot reset to defaults")
            GLib.timeout_add(200, lambda: (self._load_tuning_into_ui(), False)[1])
        else:
            self._toast(msg)

    # ------------------------------------------------------------------
    # Page 3: Safe FFB & LEDs Tester
    # ------------------------------------------------------------------
    def _build_ffb_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(18)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        scroll.set_child(outer)

        ffb_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        ffb_card.add_css_class("panel-card")
        t = Gtk.Label(label="SAFE FORCE FEEDBACK TESTER (TORQUE-CAPPED)", xalign=0)
        t.add_css_class("card-title")
        ffb_card.append(t)

        warn = Gtk.Label(
            label="Test effects are strictly capped at 25% max strength for safety on the ClubSport DD. Keep thumbs outside the rim.",
            xalign=0,
            wrap=True,
        )
        warn.add_css_class("dim-label")
        ffb_card.append(warn)

        srow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        srow.append(Gtk.Label(label="Test Strength (5% – 25%):"))
        adj = Gtk.Adjustment(value=12, lower=5, upper=25, step_increment=1, page_increment=5)
        self._ffb_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        self._ffb_scale.set_hexpand(True)
        self._ffb_scale.set_draw_value(True)
        self._ffb_scale.set_digits(0)
        srow.append(self._ffb_scale)
        ffb_card.append(srow)

        brow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        b_left = Gtk.Button(label="← Gentle Left Nudge")
        b_left.connect("clicked", lambda *_: self._run_ffb("left"))
        b_right = Gtk.Button(label="Gentle Right Nudge →")
        b_right.connect("clicked", lambda *_: self._run_ffb("right"))
        b_rumble = Gtk.Button(label="Gentle Sine Rumble")
        b_rumble.connect("clicked", lambda *_: self._run_ffb("rumble"))
        b_stop = Gtk.Button(label="STOP ALL FFB")
        b_stop.add_css_class("destructive-action")
        b_stop.connect("clicked", lambda *_: (self.monitor.stop_all_ffb(), self._toast("Stopped all FFB")))
        for b in (b_left, b_right, b_rumble, b_stop):
            brow.append(b)
        ffb_card.append(brow)
        outer.append(ffb_card)

        # LEDs card
        led_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        led_card.add_css_class("panel-card")
        lt = Gtk.Label(label="STEERING WHEEL RGB RPM & FLAG LEDs", xalign=0)
        lt.add_css_class("card-title")
        led_card.append(lt)
        self._led_info_lbl = Gtk.Label(label="Detected RGB LEDs: —", xalign=0)
        self._led_info_lbl.add_css_class("dim-label")
        led_card.append(self._led_info_lbl)

        led_btn = Gtk.Button(label="Run RPM & Flag LED Sweep Test")
        led_btn.add_css_class("accent-btn")
        led_btn.set_halign(Gtk.Align.START)
        led_btn.connect("clicked", self._on_led_sweep)
        led_card.append(led_btn)
        outer.append(led_card)

        return scroll

    def _run_ffb(self, kind: str) -> None:
        pct = int(self._ffb_scale.get_value())
        if kind == "left":
            ok, msg = self.monitor.test_constant_nudge(-1, pct)
        elif kind == "right":
            ok, msg = self.monitor.test_constant_nudge(1, pct)
        else:
            ok, msg = self.monitor.test_sine_rumble(pct)
        self._toast(msg if not ok else f"Running {kind} FFB test at {pct}%")

    def _on_led_sweep(self, *_args) -> None:
        def _worker() -> None:
            ok, msg = self.hw.run_led_sweep()
            GLib.idle_add(self._toast, msg)
        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Page 4: Game Profiles
    # ------------------------------------------------------------------
    def _build_profiles_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(18)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        scroll.set_child(outer)

        save_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        save_card.add_css_class("panel-card")
        self._prof_entry = Gtk.Entry(placeholder_text="New profile name (e.g. BeamNG Rally)...")
        self._prof_entry.set_hexpand(True)
        save_btn = Gtk.Button(label="Save Current Tuning")
        save_btn.add_css_class("accent-btn")
        save_btn.connect("clicked", self._on_save_profile)
        save_card.append(self._prof_entry)
        save_card.append(save_btn)
        outer.append(save_card)

        self._prof_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        outer.append(self._prof_list_box)
        self._refresh_profiles_ui()
        return scroll

    def _refresh_profiles_ui(self) -> None:
        while (child := self._prof_list_box.get_first_child()) is not None:
            self._prof_list_box.remove(child)

        for name, vals in self.profiles.list_profiles().items():
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.add_css_class("panel-card")
            vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            vbox.set_hexpand(True)
            t = Gtk.Label(label=name, xalign=0)
            t.add_css_class("heading")
            summary = f"SEN: {vals.get('SEN', '—')}°  •  FF: {vals.get('FF', '—')}%  •  NDP: {vals.get('NDP', '—')}%  •  INT: {vals.get('INT', '—')}  •  FUL: {vals.get('FUL', '—')}%"
            s = Gtk.Label(label=summary, xalign=0)
            s.add_css_class("dim-label")
            vbox.append(t)
            vbox.append(s)
            card.append(vbox)

            apply_btn = Gtk.Button(label="Apply")
            apply_btn.add_css_class("accent-btn")
            apply_btn.connect("clicked", self._on_apply_profile, name, vals)
            card.append(apply_btn)

            del_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete profile")
            del_btn.connect("clicked", self._on_delete_profile, name)
            card.append(del_btn)
            self._prof_list_box.append(card)

    def _on_save_profile(self, *_args) -> None:
        name = self._prof_entry.get_text().strip()
        if not name:
            self._toast("Enter a profile name first")
            return
        vals = self.hw.read_all_tuning()
        if not vals:
            self._toast("No tuning values readable (switch wheelbase to Red PC Mode)")
            return
        self.profiles.save(name, vals)
        self._prof_entry.set_text("")
        self._refresh_profiles_ui()
        self._toast(f"Saved profile '{name}'")

    def _on_apply_profile(self, _btn: Gtk.Button, name: str, vals: Dict[str, int]) -> None:
        errors = 0
        last_err = ""
        for k, v in vals.items():
            ok, msg = self.hw.write_tuning(k, v)
            if not ok:
                errors += 1
                last_err = msg
        self._load_tuning_into_ui()
        if errors == 0:
            self._toast(f"Applied profile '{name}'")
        else:
            self._toast(f"Could not apply '{name}': {last_err}")

    def _on_delete_profile(self, _btn: Gtk.Button, name: str) -> None:
        self.profiles.delete(name)
        self._refresh_profiles_ui()
        self._toast(f"Deleted profile '{name}'")

    # ------------------------------------------------------------------
    # Page 5: My Garage (All 3 Wheels + Wheelbase + Pedals)
    # ------------------------------------------------------------------
    def _build_garage_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(18)
        outer.set_margin_start(16)
        outer.set_margin_end(16)
        scroll.set_child(outer)

        intro = Gtk.Label(
            label="Hot-swap any of your three Fanatec steering wheels while centered and idle — the active rim highlights automatically below.",
            xalign=0,
            wrap=True,
        )
        intro.add_css_class("dim-label")
        outer.append(intro)

        # Wheels grid
        w_title = Gtk.Label(label="MY STEERING WHEELS (HOT-SWAP READY)", xalign=0)
        w_title.add_css_class("card-title")
        outer.append(w_title)

        w_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        w_row.set_homogeneous(True)
        wheels = [
            (
                "wheel_formula_v2.png",
                "ClubSport Formula V2",
                "270mm Carbon • 9 RPM + 6 Flag RGB LEDs • Dual MPS rotary dials & analog joystick.\nTip: Set MPS = ENC or PULSE in wheel menu.",
            ),
            (
                "wheel_flat2_v2.png",
                "ClubSport Flat 2 V2",
                "Compact flat-bottom GT/track suede rim with motorsport button cluster & quick-release.",
            ),
            (
                "wheel_csl_p1_v2.png",
                "CSL P1 V2 (QR2 Lite)",
                "300mm round all-rounder for rally, drift & BeamNG.\nNote: QR2 Lite auto-engages low-torque mode on ClubSport DD.",
            ),
        ]
        for asset, title, desc in wheels:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("panel-card")
            badge = Gtk.Label(label="STANDBY")
            badge.add_css_class("dim-label")
            badge.set_halign(Gtk.Align.END)
            card.append(badge)
            card.append(_load_picture(asset, 210, 175))
            tl = Gtk.Label(label=title, xalign=0)
            tl.add_css_class("heading")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("dim-label")
            card.append(tl)
            card.append(dl)
            self._garage_cards[asset] = (card, badge)
            w_row.append(card)
        outer.append(w_row)

        # Base & Pedals row
        b_title = Gtk.Label(label="WHEELBASE & PEDALS", xalign=0)
        b_title.add_css_class("card-title")
        outer.append(b_title)

        bp_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        bp_row.set_homogeneous(True)
        for asset, title, desc in (
            ("wheelbase_csdd.png", "ClubSport DD Wheelbase", "Direct Drive with QR2 & FullForce • Run in Red (PC Mode) for full Linux tuning menu."),
            ("pedals_csl.png", "CSL Pedals", "Connected via wheelbase RJ12 • Full 16-bit linear Hall-sensor resolution on Linux."),
        ):
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
            card.add_css_class("panel-card")
            card.append(_load_picture(asset, 145, 120))
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            vb.set_valign(Gtk.Align.CENTER)
            tl = Gtk.Label(label=title, xalign=0)
            tl.add_css_class("heading")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("dim-label")
            vb.append(tl)
            vb.append(dl)
            card.append(vb)
            bp_row.append(card)
        outer.append(bp_row)

        return scroll

    # ------------------------------------------------------------------
    # Permissions, Rescan & Polling
    # ------------------------------------------------------------------
    def _on_enable_permissions(self, *_args) -> None:
        def _worker() -> None:
            ok, msg = FanatecHardware.install_udev_rules()
            GLib.idle_add(self._after_enable_permissions, ok, msg)
        threading.Thread(target=_worker, daemon=True).start()

    def _after_enable_permissions(self, ok: bool, msg: str) -> None:
        self._toast(msg)
        self._rescan_hardware(show_toast=False)

    def _rescan_hardware(self, show_toast: bool = False) -> None:
        info = self.hw.refresh()
        self._header_title.set_subtitle(info.base_name)
        self._hero_rim_lbl.set_label(info.rim_name)
        self._hero_sub_lbl.set_label(
            f"{info.base_name}  •  USB {info.usb_id or '—'}  •  Base FW {info.fw_base}  •  Rim FW {info.fw_rim}"
        )
        self._side_base.set_label(info.base_name)
        self._side_rim.set_label(info.rim_name)

        self._mode_badge.remove_css_class("badge-ok")
        self._mode_badge.remove_css_class("badge-warn")
        if not info.hid_path:
            self._mode_badge.set_label("DISCONNECTED")
            self._mode_badge.add_css_class("badge-warn")
        elif info.is_compat_mode:
            self._mode_badge.set_label("COMPAT MODE (YELLOW)")
            self._mode_badge.add_css_class("badge-warn")
        else:
            self._mode_badge.set_label("PC MODE (RED)")
            self._mode_badge.add_css_class("badge-ok")

        self._perm_banner.set_revealed(
            bool(info.hid_path) and not info.is_compat_mode and not info.tuning_writable
        )
        self._compat_banner.set_revealed(info.is_compat_mode)

        # Update wheel PNG in live rotating view
        self._wheel_view.set_image(ASSETS_DIR / info.rim_asset)

        # Update Garage active card highlight
        for asset, (card, badge) in self._garage_cards.items():
            is_cur = (asset == info.rim_asset and bool(info.hid_path))
            card.remove_css_class("panel-card")
            card.remove_css_class("panel-card-active")
            card.add_css_class("panel-card-active" if is_cur else "panel-card")
            badge.remove_css_class("badge-active")
            badge.remove_css_class("dim-label")
            if is_cur:
                badge.set_label("ATTACHED")
                badge.add_css_class("badge-active")
            else:
                badge.set_label("STANDBY")
                badge.add_css_class("dim-label")

        self._led_info_lbl.set_label(
            f"Detected RGB LEDs on current rim: {len(info.led_paths)}"
        )

        # Restart evdev monitor if event path changed
        if info.event_path != self._last_event_path:
            self._last_event_path = info.event_path or ""
            self.monitor.start(info.event_path)

        self._load_tuning_into_ui()
        self._last_rim_sig = f"{info.usb_id}:{info.rim_id}:{info.rim_name}:{info.event_path}"
        if show_toast:
            self._toast(f"Detected: {info.rim_name}")

    def _poll_hotswap(self) -> bool:
        info = self.hw.refresh()
        sig = f"{info.usb_id}:{info.rim_id}:{info.rim_name}:{info.event_path}"
        if sig != self._last_rim_sig:
            self._rescan_hardware(show_toast=True)
        return True

    def _ensure_button_pills(self, codes: list[int]) -> None:
        if len(self._btn_pills) == len(codes) and all(c in self._btn_pills for c in codes):
            return
        while (child := self._btn_flow.get_first_child()) is not None:
            self._btn_flow.remove(child)
        self._btn_pills.clear()
        for idx, code in enumerate(codes, start=1):
            lbl = Gtk.Label(label=str(idx))
            lbl.add_css_class("btn-pill")
            self._btn_flow.append(lbl)
            self._btn_pills[code] = lbl

    def _on_two_pedal_toggled(self, btn: Gtk.ToggleButton) -> None:
        two = btn.get_active()
        btn.set_label("2-Pedal" if two else "3-Pedal")
        self._pedal_view.set_two_pedal(two)

    def _poll_inputs(self) -> bool:
        st = self.monitor.snapshot()
        self._wheel_view.set_angle(st.steering_norm, self.hw.info.range_deg)
        self._pedal_view.set_values(st.accel, st.brake, st.clutch)
        if self._two_pedal_btn.get_active():
            self._pedal_raw_lbl.set_label(
                f"Brake: {st.brake * 100:.0f}%  •  Gas: {st.accel * 100:.0f}%"
            )
        else:
            self._pedal_raw_lbl.set_label(
                f"Clutch: {st.clutch * 100:.0f}%  •  Brake: {st.brake * 100:.0f}%  •  Gas: {st.accel * 100:.0f}%"
            )
        self._joy_view.set_values(st.joy_x, st.joy_y, st.hat_x, st.hat_y, st.funky_press)
        self._last_btn_lbl.set_label(st.last_button_label)

        if st.button_codes:
            self._ensure_button_pills(st.button_codes)
            for code, pill in self._btn_pills.items():
                pressed = code in st.pressed_buttons
                if pressed and not pill.has_css_class("btn-pill-on"):
                    pill.remove_css_class("btn-pill")
                    pill.add_css_class("btn-pill-on")
                elif not pressed and pill.has_css_class("btn-pill-on"):
                    pill.remove_css_class("btn-pill-on")
                    pill.add_css_class("btn-pill")

        if st.recent_events:
            self._recent_lbl.set_label("Recent: " + "  |  ".join(list(st.recent_events)[:5]))
        return True


class FanatecControlApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="io.github.fanatec_control_linux")

    def do_activate(self) -> None:
        style_mgr = Adw.StyleManager.get_default()
        style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)

        css = Gtk.CssProvider()
        css.load_from_data(CUSTOM_CSS.encode("utf-8"))
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        win = self.props.active_window
        if not win:
            win = FanatecControlWindow(self)
        win.present()


def main() -> int:
    app = FanatecControlApp()
    return app.run(None)
