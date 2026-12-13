"""Fanatec Control Linux - Sleek GTK4/Libadwaita UI modeled after Fanatec Control Panel."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Dict, List, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gtk

from .hardware import TUNING_SPECS, FanatecHardware
from .input_monitor import InputMonitor
from .profiles import ProfileManager
from .telemetry import BeamNGTelemetry
from .widgets import JoystickView, PedalBarView, SteeringWheelView

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

CUSTOM_CSS = """
window, .background {
    background-color: #0d0f13;
    color: #f1f5f9;
}
headerbar {
    background-color: #13161d;
    border-bottom: 1px solid rgba(255, 255, 255, 0.07);
    box-shadow: none;
}
.sidebar-box {
    background-color: #13161d;
    border-right: 1px solid rgba(255, 255, 255, 0.07);
}
.brand-bar {
    border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    padding: 18px 16px 14px 16px;
}
.brand-title {
    font-size: 18px;
    font-weight: 900;
    letter-spacing: 2.2px;
    color: #ffffff;
}
.brand-sub {
    color: #e11d2e;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 1.6px;
}
.nav-row {
    border-radius: 6px;
    margin: 2px 10px;
    padding: 9px 12px;
    color: #94a3b8;
    font-weight: 600;
}
.nav-row:selected {
    background-color: rgba(225, 29, 46, 0.16);
    color: #ffffff;
    border-left: 3px solid #e11d2e;
}
.panel-card {
    background-color: #161922;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 10px;
    padding: 16px;
}
.panel-card-active {
    background-color: #191d28;
    border: 1.5px solid #e11d2e;
    border-radius: 10px;
    padding: 16px;
}
.hw-card {
    background-color: #161922;
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 10px;
    padding: 14px;
}
.section-label {
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 1.2px;
    color: #7c8798;
}
.value-readout {
    font-size: 13px;
    font-weight: 800;
    color: #f8fafc;
}
.badge-ok {
    background-color: rgba(34, 197, 94, 0.14);
    color: #4ade80;
    border: 1px solid rgba(74, 222, 128, 0.32);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 10.5px;
    font-weight: 800;
}
.badge-warn {
    background-color: rgba(245, 158, 11, 0.14);
    color: #fbbf24;
    border: 1px solid rgba(251, 191, 36, 0.32);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 10.5px;
    font-weight: 800;
}
.badge-active {
    background-color: #e11d2e;
    color: #ffffff;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.6px;
}
scale trough highlight {
    background-color: #e11d2e;
}
.accent-btn {
    background-color: #e11d2e;
    color: #ffffff;
    font-weight: 700;
}
.accent-btn:hover {
    background-color: #f42c3d;
}
.btn-pill {
    background-color: rgba(255, 255, 255, 0.05);
    color: #7c8798;
    border-radius: 5px;
    padding: 3px 6px;
    font-size: 11px;
    font-weight: 700;
    min-width: 28px;
}
.btn-pill-on {
    background-color: #e11d2e;
    color: #ffffff;
    border-radius: 5px;
    padding: 3px 6px;
    font-size: 11px;
    font-weight: 800;
    min-width: 28px;
}
.last-btn-label {
    background-color: rgba(225, 29, 46, 0.14);
    border: 1px solid rgba(225, 29, 46, 0.38);
    border-radius: 6px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 700;
    color: #ffffff;
}
"""


def _load_picture(filename: str, max_w: int = 190, max_h: int = 130) -> Gtk.Picture:
    pic = Gtk.Picture()
    pic.set_can_shrink(True)
    pic.set_content_fit(Gtk.ContentFit.CONTAIN)
    pic.set_size_request(max_w, max_h)
    _set_picture_file(pic, filename, max_w, max_h)
    return pic


def _set_picture_file(pic: Gtk.Picture, filename: str, max_w: int = 190, max_h: int = 130) -> None:
    if not filename:
        pic.set_pixbuf(None)
        return
    path = ASSETS_DIR / filename
    if path.exists():
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(path), max_w, max_h, True)
            pic.set_pixbuf(pb)
            return
        except Exception:
            pass
    pic.set_pixbuf(None)


class FanatecControlWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Fanatec Control Panel")
        self.set_default_size(1200, 760)

        self.hw = FanatecHardware()
        self.monitor = InputMonitor()
        self.profiles = ProfileManager()
        self.telemetry = BeamNGTelemetry(self.hw, port=4444)

        self._last_rim_sig = ""
        self._last_event_path = ""
        self._suppress_tuning_cb = False

        # Multi-widget sync: a tuning key (like FF, SEN, brF, BLI) can have sliders on multiple tabs
        self._tuning_scales: Dict[str, List[Gtk.Scale]] = {}
        self._tuning_val_labels: Dict[str, List[Gtk.Label]] = {}
        self._slot_buttons: Dict[int, Gtk.ToggleButton] = {}
        self._btn_pills: Dict[int, Gtk.Label] = {}
        self._garage_cards: Dict[str, tuple[Gtk.Box, Gtk.Label]] = {}
        self._current_ff_pct: int = 100

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._toast_overlay.set_child(root)

        root.append(self._build_sidebar())

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.set_hexpand(True)
        right.set_vexpand(True)
        root.append(right)

        # Headerbar
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(True)
        self._header_title = Adw.WindowTitle(
            title="Overview",
            subtitle=self.hw.info.base_name,
        )
        header.set_title_widget(self._header_title)

        self._mode_badge = Gtk.Label(label="OFFLINE")
        self._mode_badge.add_css_class("badge-warn")
        header.pack_end(self._mode_badge)

        refresh_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Rescan Fanatec hardware")
        refresh_btn.connect("clicked", lambda *_: self._rescan_hardware(show_toast=True))
        header.pack_end(refresh_btn)
        right.append(header)

        # Permission banner (shown when tuning OR RGB LEDs aren't writable yet)
        self._perm_banner = Adw.Banner(
            title="Authorize once to enable full Tuning Menu & RGB LED write permissions"
        )
        self._perm_banner.set_button_label("Enable Permissions")
        self._perm_banner.connect("button-clicked", self._on_enable_permissions)
        right.append(self._perm_banner)

        # Compatibility mode banner
        self._compat_banner = Adw.Banner(
            title="Wheelbase is in Yellow (Compatibility) Mode — tap the power button to switch to Red (PC Mode)"
        )
        right.append(self._compat_banner)

        # Content stack
        self._stack = Gtk.Stack()
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        right.append(self._stack)

        self._stack.add_named(self._build_overview_page(), "overview")
        self._stack.add_named(self._build_wheel_page(), "wheel")
        self._stack.add_named(self._build_tuning_page(), "tuning")
        self._stack.add_named(self._build_profiles_page(), "profiles")
        self._stack.add_named(self._build_garage_page(), "garage")

        self._rescan_hardware(show_toast=False)
        GLib.timeout_add(33, self._poll_inputs)
        GLib.timeout_add(1200, self._poll_hotswap)
        self.connect("close-request", self._on_close)

    def _toast(self, msg: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast(title=msg, timeout=3))

    def _on_close(self, *_args) -> bool:
        self.telemetry.stop()
        self.monitor.stop()
        return False

    # ------------------------------------------------------------------
    # Sidebar (Fanatec Control Panel Style)
    # ------------------------------------------------------------------
    def _build_sidebar(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("sidebar-box")
        box.set_size_request(215, -1)

        brand = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        brand.add_css_class("brand-bar")
        t = Gtk.Label(label="FANATEC", xalign=0)
        t.add_css_class("brand-title")
        s = Gtk.Label(label="CONTROL PANEL • LINUX", xalign=0)
        s.add_css_class("brand-sub")
        brand.append(t)
        brand.append(s)
        box.append(brand)

        nav = Gtk.ListBox()
        nav.set_selection_mode(Gtk.SelectionMode.SINGLE)
        nav.set_margin_top(10)
        nav.add_css_class("navigation-sidebar")

        items = [
            ("overview", "go-home-symbolic", "Overview"),
            ("wheel", "input-gaming-symbolic", "Steering Wheel"),
            ("tuning", "preferences-system-symbolic", "Tuning Menu"),
            ("profiles", "document-save-symbolic", "Profiles"),
            ("garage", "view-grid-symbolic", "My Garage"),
        ]
        for page_id, icon_name, label in items:
            row = Gtk.ListBoxRow()
            row.add_css_class("nav-row")
            row._page_id = page_id      # type: ignore[attr-defined]
            row._page_title = label     # type: ignore[attr-defined]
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

        foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        foot.set_margin_start(14)
        foot.set_margin_end(14)
        foot.set_margin_bottom(14)
        self._side_base = Gtk.Label(label="Base: —", xalign=0, ellipsize=3)
        self._side_base.add_css_class("dim-label")
        self._side_rim = Gtk.Label(label="Wheel: —", xalign=0, ellipsize=3)
        self._side_rim.add_css_class("dim-label")
        foot.append(self._side_base)
        foot.append(self._side_rim)
        box.append(foot)
        return box

    def _on_nav_selected(self, _lb: Gtk.ListBox, row: Optional[Gtk.ListBoxRow]) -> None:
        if row is not None:
            self._stack.set_visible_child_name(row._page_id)      # type: ignore[attr-defined]
            self._header_title.set_title(row._page_title)         # type: ignore[attr-defined]

    # ------------------------------------------------------------------
    # Helper: Reusable Synced Tuning Slider
    # ------------------------------------------------------------------
    def _make_tuning_row(
        self, key: str, title: str, subtitle: str, lo: int, hi: int, step: int, unit: str
    ) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tl = Gtk.Label(label=title, xalign=0)
        tl.set_hexpand(True)
        vl = Gtk.Label(label="—", xalign=1)
        vl.add_css_class("value-readout")
        top.append(tl)
        top.append(vl)
        outer.append(top)

        if subtitle:
            sl = Gtk.Label(label=subtitle, xalign=0, wrap=True)
            sl.add_css_class("dim-label")
            outer.append(sl)

        adj = Gtk.Adjustment(value=lo, lower=lo, upper=hi, step_increment=step, page_increment=step * 5)
        scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL, adjustment=adj)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.connect("value-changed", self._on_tuning_slider_changed, key, step, unit)
        outer.append(scale)

        self._tuning_scales.setdefault(key, []).append(scale)
        self._tuning_val_labels.setdefault(key, []).append(vl)
        return outer

    def _make_ffb_test_bar(self) -> Gtk.Box:
        brow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_left = Gtk.Button(label="← Test Left")
        b_left.connect("clicked", lambda *_: self._run_ffb("left"))
        b_right = Gtk.Button(label="Test Right →")
        b_right.connect("clicked", lambda *_: self._run_ffb("right"))
        b_rumble = Gtk.Button(label="Test Rumble")
        b_rumble.connect("clicked", lambda *_: self._run_ffb("rumble"))
        b_stop = Gtk.Button(label="Stop FFB")
        b_stop.add_css_class("destructive-action")
        b_stop.connect("clicked", lambda *_: (self.monitor.stop_all_ffb(), self._toast("Stopped all FFB")))
        for b in (b_left, b_right, b_rumble, b_stop):
            brow.append(b)
        return brow

    # ------------------------------------------------------------------
    # Page 1: Overview (Fanatec Control Panel Main Dashboard)
    # ------------------------------------------------------------------
    def _build_overview_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        outer.set_margin_top(16)
        outer.set_margin_bottom(20)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.set_child(outer)

        # 3-Card Connected Hardware Strip (compact)
        hw_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hw_strip.set_homogeneous(True)
        outer.append(hw_strip)

        # Card A: Wheelbase
        c_base = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        c_base.add_css_class("hw-card")
        c_base.append(_load_picture("wheelbase_csdd.png", 95, 68))
        vb_b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        vb_b.set_valign(Gtk.Align.CENTER)
        lb = Gtk.Label(label="WHEEL BASE", xalign=0)
        lb.add_css_class("section-label")
        self._ov_base_name = Gtk.Label(label="ClubSport DD", xalign=0, ellipsize=3)
        self._ov_base_name.add_css_class("heading")
        self._ov_base_fw = Gtk.Label(label="Firmware: —", xalign=0, ellipsize=3)
        self._ov_base_fw.add_css_class("dim-label")
        vb_b.append(lb)
        vb_b.append(self._ov_base_name)
        vb_b.append(self._ov_base_fw)
        c_base.append(vb_b)
        hw_strip.append(c_base)

        # Card B: Attached Steering Wheel (updates live on hot-swap!)
        c_rim = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        c_rim.add_css_class("panel-card-active")
        self._ov_rim_pic = _load_picture("", 95, 68)
        c_rim.append(self._ov_rim_pic)
        vb_r = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        vb_r.set_valign(Gtk.Align.CENTER)
        lr = Gtk.Label(label="STEERING WHEEL", xalign=0)
        lr.add_css_class("section-label")
        self._ov_rim_name = Gtk.Label(label="Detecting wheel...", xalign=0, ellipsize=3)
        self._ov_rim_name.add_css_class("heading")
        self._ov_rim_fw = Gtk.Label(label="Firmware: —", xalign=0, ellipsize=3)
        self._ov_rim_fw.add_css_class("dim-label")
        vb_r.append(lr)
        vb_r.append(self._ov_rim_name)
        vb_r.append(self._ov_rim_fw)
        c_rim.append(vb_r)
        hw_strip.append(c_rim)

        # Card C: Pedals
        c_ped = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        c_ped.add_css_class("hw-card")
        c_ped.append(_load_picture("pedals_csl.png", 95, 68))
        vb_p = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        vb_p.set_valign(Gtk.Align.CENTER)
        lp = Gtk.Label(label="PEDALS", xalign=0)
        lp.add_css_class("section-label")
        t_ped = Gtk.Label(label="CSL Pedals", xalign=0)
        t_ped.add_css_class("heading")
        s_ped = Gtk.Label(label="RJ12 • 16-bit Linear", xalign=0)
        s_ped.add_css_class("dim-label")
        vb_p.append(lp)
        vb_p.append(t_ped)
        vb_p.append(s_ped)
        c_ped.append(vb_p)
        hw_strip.append(c_ped)

        # Live Wheel Rotation + Live Linear Pedals right on the Main Screen!
        live_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        outer.append(live_row)

        # Left: Live Rotating Steering Wheel
        w_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        w_card.add_css_class("panel-card")
        w_card.set_hexpand(True)
        wl = Gtk.Label(label="LIVE STEERING ROTATION", xalign=0)
        wl.add_css_class("section-label")
        w_card.append(wl)
        self._wheel_view = SteeringWheelView()
        w_card.append(self._wheel_view)
        live_row.append(w_card)

        # Right: Live Linear Pedals
        p_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        p_card.add_css_class("panel-card")
        p_card.set_size_request(340, -1)
        p_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pl = Gtk.Label(label="LINEAR PEDALS (16-BIT)", xalign=0)
        pl.add_css_class("section-label")
        pl.set_hexpand(True)
        p_hdr.append(pl)
        self._two_pedal_btn = Gtk.ToggleButton(label="2-Pedal")
        self._two_pedal_btn.set_active(True)
        self._two_pedal_btn.connect("toggled", self._on_two_pedal_toggled)
        p_hdr.append(self._two_pedal_btn)
        p_card.append(p_hdr)
        self._pedal_view = PedalBarView()
        p_card.append(self._pedal_view)
        self._pedal_raw_lbl = Gtk.Label(label="Brake: 0%  •  Gas: 0%", xalign=0.5)
        self._pedal_raw_lbl.add_css_class("value-readout")
        p_card.append(self._pedal_raw_lbl)
        live_row.append(p_card)

        # Quick Tuning & Force Feedback Test Card (Right on Main Menu!)
        quick = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        quick.add_css_class("panel-card")
        qt = Gtk.Label(label="QUICK SETUP & FORCE FEEDBACK TEST", xalign=0)
        qt.add_css_class("section-label")
        quick.append(qt)

        grid = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        grid.set_homogeneous(True)
        quick.append(grid)

        # Left half: SEN + presets
        left_q = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left_q.append(
            self._make_tuning_row("SEN", "Steering Range (SEN)", "Rotation lock in degrees (2530 = AUTO)", 90, 2530, 10, "°")
        )
        qrow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for label, val in (("360°", 360), ("540°", 540), ("900°", 900), ("1080°", 1080), ("AUTO", 2530)):
            b = Gtk.Button(label=label)
            b.connect("clicked", lambda _w, v=val: self._quick_set_sen(v))
            qrow.append(b)
        left_q.append(qrow)
        grid.append(left_q)

        # Right half: FF (0-100%, synced with Tuning Menu!) + FFB Test buttons
        right_q = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        right_q.append(
            self._make_tuning_row("FF", "Force Feedback Strength (FF)", "Synced with Tuning Menu & FFB Test (0–100%)", 0, 100, 1, "%")
        )
        right_q.append(self._make_ffb_test_bar())
        grid.append(right_q)

        # Bottom quick actions: Calibrate Center + LED Test
        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        center_btn = Gtk.Button(label="Calibrate Wheel Center")
        center_btn.connect("clicked", self._on_center_clicked)
        led_btn = Gtk.Button(label="Test LEDs & Display")
        led_btn.add_css_class("accent-btn")
        led_btn.connect("clicked", self._on_led_sweep)
        act_row.append(center_btn)
        act_row.append(led_btn)
        quick.append(act_row)

        outer.append(quick)

        # Live Sim Telemetry Card (Assetto Corsa, AC EVO, AC Rally, BeamNG.drive)
        tel_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        tel_card.add_css_class("panel-card")
        t_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        t_left.set_hexpand(True)
        tl_hdr = Gtk.Label(label="LIVE SIM TELEMETRY (AC • AC EVO • AC RALLY • BEAMNG)", xalign=0)
        tl_hdr.add_css_class("section-label")
        self._tel_status_lbl = Gtk.Label(label="Waiting for Assetto Corsa / AC EVO / AC Rally / BeamNG...", xalign=0)
        self._tel_status_lbl.add_css_class("dim-label")
        t_left.append(tl_hdr)
        t_left.append(self._tel_status_lbl)
        tel_card.append(t_left)

        disp_lbl = Gtk.Label(label="Display:")
        disp_lbl.add_css_class("dim-label")
        tel_card.append(disp_lbl)

        self._tel_disp_dd = Gtk.DropDown.new_from_strings(["Speed (MPH)", "Speed (KM/H)", "Gear", "Off"])
        self._tel_disp_dd.set_valign(Gtk.Align.CENTER)
        self._tel_disp_dd.connect("notify::selected", self._on_tel_display_changed)
        tel_card.append(self._tel_disp_dd)

        self._tel_switch = Gtk.Switch()
        self._tel_switch.set_valign(Gtk.Align.CENTER)
        self._tel_switch.connect("state-set", self._on_tel_toggled)
        self._tel_switch.set_active(True)
        tel_card.append(self._tel_switch)
        outer.append(tel_card)

        return scroll

    # ------------------------------------------------------------------
    # Page 2: Steering Wheel (Buttons, Rotary Dials, Joystick & FunkySwitch)
    # ------------------------------------------------------------------
    def _build_wheel_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(16)
        outer.set_margin_bottom(20)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.set_child(outer)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        outer.append(top)

        # Left: Live Rotating Steering Wheel (also shown on Steering Wheel page)
        w_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        w_card.add_css_class("panel-card")
        w_card.set_hexpand(True)
        wl = Gtk.Label(label="STEERING WHEEL POSITION", xalign=0)
        wl.add_css_class("section-label")
        w_card.append(wl)
        self._wheel_view_tab = SteeringWheelView()
        w_card.append(self._wheel_view_tab)
        top.append(w_card)

        # Right: Analog Joystick/FunkySwitch + FFB & LED Test
        r_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        r_col.set_size_request(390, -1)
        top.append(r_col)

        j_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        j_card.add_css_class("panel-card")
        jl = Gtk.Label(label="ANALOG JOYSTICK & FUNKYSWITCH", xalign=0)
        jl.add_css_class("section-label")
        j_card.append(jl)
        self._joy_view = JoystickView()
        j_card.append(self._joy_view)
        r_col.append(j_card)

        f_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        f_card.add_css_class("panel-card")
        fl = Gtk.Label(label="FORCE FEEDBACK & LED TEST (USES FF %)", xalign=0)
        fl.add_css_class("section-label")
        f_card.append(fl)
        f_card.append(self._make_ffb_test_bar())
        led_b = Gtk.Button(label="Test LEDs & Display")
        led_b.add_css_class("accent-btn")
        led_b.set_halign(Gtk.Align.START)
        led_b.connect("clicked", self._on_led_sweep)
        f_card.append(led_b)
        r_col.append(f_card)

        # Bottom: Buttons & Rotary Dials Matrix
        btn_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        btn_card.add_css_class("panel-card")
        b_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bl = Gtk.Label(label="BUTTONS, PADDLES & ROTARY DIALS", xalign=0)
        bl.add_css_class("section-label")
        bl.set_hexpand(True)
        b_top.append(bl)
        self._last_btn_lbl = Gtk.Label(label="Press any button, paddle, or rotary dial...")
        self._last_btn_lbl.add_css_class("last-btn-label")
        b_top.append(self._last_btn_lbl)
        btn_card.append(b_top)

        self._btn_flow = Gtk.FlowBox()
        self._btn_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self._btn_flow.set_max_children_per_line(18)
        self._btn_flow.set_min_children_per_line(12)
        self._btn_flow.set_column_spacing(4)
        self._btn_flow.set_row_spacing(4)
        btn_card.append(self._btn_flow)

        self._recent_lbl = Gtk.Label(label="Recent: —", xalign=0, wrap=True)
        self._recent_lbl.add_css_class("dim-label")
        btn_card.append(self._recent_lbl)
        outer.append(btn_card)

        return scroll

    # ------------------------------------------------------------------
    # Page 4: Tuning Menu (2-Column Fanatec Control Panel Layout)
    # ------------------------------------------------------------------
    def _build_tuning_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(16)
        outer.set_margin_bottom(20)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.set_child(outer)

        # Top control bar: Slots S_1-S_5, FFS, Center, Reset
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.add_css_class("panel-card")
        sl = Gtk.Label(label="SETUP SLOT:")
        sl.add_css_class("section-label")
        bar.append(sl)

        slot_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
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

        sp = Gtk.Box()
        sp.set_hexpand(True)
        bar.append(sp)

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

        # 2-Column Tuning Grid
        cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        cols.set_homogeneous(True)
        outer.append(cols)

        left_keys = {"SEN", "FF", "NDP", "NFR", "NIN", "INT", "FEI"}
        left_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left_card.add_css_class("panel-card")
        lh = Gtk.Label(label="STEERING & CORE FORCE FEEDBACK", xalign=0)
        lh.add_css_class("section-label")
        left_card.append(lh)

        right_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right_card.add_css_class("panel-card")
        rh = Gtk.Label(label="GAME EFFECTS, FULLFORCE & PEDALS", xalign=0)
        rh.add_css_class("section-label")
        right_card.append(rh)

        for key, title, desc, lo, hi, step, unit in TUNING_SPECS:
            row = self._make_tuning_row(key, title, desc, lo, hi, step, unit)
            if key in left_keys:
                left_card.append(row)
            else:
                right_card.append(row)

        # Inline FFB Test bar right inside Tuning Menu (uses FF %!)
        left_card.append(self._make_ffb_test_bar())

        cols.append(left_card)
        cols.append(right_card)
        return scroll

    # ------------------------------------------------------------------
    # Page 5: Profiles
    # ------------------------------------------------------------------
    def _build_profiles_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(16)
        outer.set_margin_bottom(20)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.set_child(outer)

        save_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        save_card.add_css_class("panel-card")
        self._prof_entry = Gtk.Entry(placeholder_text="Save current tuning as profile (e.g. BeamNG Drift)...")
        self._prof_entry.set_hexpand(True)
        save_btn = Gtk.Button(label="Save Profile")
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
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            vb.set_hexpand(True)
            t = Gtk.Label(label=name, xalign=0)
            t.add_css_class("heading")
            s = Gtk.Label(
                label=f"SEN: {vals.get('SEN', '—')}°  •  FF: {vals.get('FF', '—')}%  •  NDP: {vals.get('NDP', '—')}%  •  INT: {vals.get('INT', '—')}  •  FUL: {vals.get('FUL', '—')}%",
                xalign=0,
            )
            s.add_css_class("dim-label")
            vb.append(t)
            vb.append(s)
            card.append(vb)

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
            self._toast("No tuning values readable")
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
        self._toast(f"Applied profile '{name}'" if errors == 0 else f"Error: {last_err}")

    def _on_delete_profile(self, _btn: Gtk.Button, name: str) -> None:
        self.profiles.delete(name)
        self._refresh_profiles_ui()
        self._toast(f"Deleted profile '{name}'")

    # ------------------------------------------------------------------
    # Page 6: My Garage (All 3 Hot-Swappable Wheels)
    # ------------------------------------------------------------------
    def _build_garage_page(self) -> Gtk.ScrolledWindow:
        scroll = Gtk.ScrolledWindow()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        outer.set_margin_top(16)
        outer.set_margin_bottom(20)
        outer.set_margin_start(20)
        outer.set_margin_end(20)
        scroll.set_child(outer)

        intro = Gtk.Label(
            label="Hot-swap between any of your three Fanatec wheels while centered & idle — the active wheel highlights automatically.",
            xalign=0,
            wrap=True,
        )
        intro.add_css_class("dim-label")
        outer.append(intro)

        w_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        w_row.set_homogeneous(True)
        wheels = [
            (
                "wheel_formula_v2.png",
                "ClubSport Formula V2 / V2.5X",
                "270mm Carbon • 9 RPM + 6 Flag RGB LEDs • Dual MPS rotary dials & analog joystick.\nTip: Set MPS = ENC or PULSE in wheel menu.",
            ),
            (
                "wheel_flat2_v2.png",
                "ClubSport Flat 2 V2",
                "Compact flat-bottom GT/track suede rim with motorsport button cluster.",
            ),
            (
                "wheel_csl_p1_v2.png",
                "CSL P1 V2 (QR2 Lite)",
                "300mm round all-rounder for BeamNG, rally & drift.\nNote: QR2 Lite auto-engages low-torque mode on ClubSport DD.",
            ),
        ]
        for asset, title, desc in wheels:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card.add_css_class("panel-card")
            badge = Gtk.Label(label="STANDBY")
            badge.add_css_class("dim-label")
            badge.set_halign(Gtk.Align.END)
            card.append(badge)
            card.append(_load_picture(asset, 230, 165))
            tl = Gtk.Label(label=title, xalign=0)
            tl.add_css_class("heading")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("dim-label")
            card.append(tl)
            card.append(dl)
            self._garage_cards[asset] = (card, badge)
            w_row.append(card)
        outer.append(w_row)
        return scroll

    # ------------------------------------------------------------------
    # Tuning Sync, Actions & Live Polling
    # ------------------------------------------------------------------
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
            if "FF" in vals:
                self._current_ff_pct = max(1, min(100, vals["FF"]))
            slot = vals.get("SLOT")
            if slot in self._slot_buttons:
                self._slot_buttons[slot].set_active(True)
            ffs = vals.get("FFS")
            if ffs is not None:
                self._ffs_btn.set_active(ffs == 1)
                self._ffs_btn.set_label("FFS: Linear" if ffs == 1 else "FFS: Peak")

            for key, _title, _desc, lo, hi, _step, unit in TUNING_SPECS:
                scales = self._tuning_scales.get(key, [])
                labels = self._tuning_val_labels.get(key, [])
                if key in vals:
                    v = max(lo, min(hi, vals[key]))
                    txt = self._format_tuning_val(key, v, unit)
                    for sc in scales:
                        sc.set_sensitive(True)
                        sc.set_value(v)
                    for lb in labels:
                        lb.set_label(txt)
                else:
                    for sc in scales:
                        sc.set_sensitive(False)
                    for lb in labels:
                        lb.set_label("N/A")
        finally:
            self._suppress_tuning_cb = False

    def _on_tuning_slider_changed(self, scale: Gtk.Scale, key: str, step: int, unit: str) -> None:
        raw = int(round(scale.get_value() / step) * step)
        txt = self._format_tuning_val(key, raw, unit)
        for lb in self._tuning_val_labels.get(key, []):
            lb.set_label(txt)
        if self._suppress_tuning_cb:
            return

        # Sync any duplicate sliders for the same key (e.g. FF / SEN / brF across tabs)
        self._suppress_tuning_cb = True
        try:
            for other in self._tuning_scales.get(key, []):
                if other is not scale:
                    other.set_value(raw)
        finally:
            self._suppress_tuning_cb = False

        if key == "FF":
            self._current_ff_pct = max(1, min(100, raw))

        ok, msg = self.hw.write_tuning(key, raw)
        if not ok:
            self._toast(msg)

    def _quick_set_sen(self, deg: int) -> None:
        ok, msg = self.hw.write_tuning("SEN", deg)
        if ok:
            self._toast(f"Steering rotation set to {'AUTO' if deg >= 2520 else f'{deg}°'}")
            self._load_tuning_into_ui()
        else:
            self._toast(msg)

    def _on_slot_toggled(self, btn: Gtk.ToggleButton, slot: int) -> None:
        if self._suppress_tuning_cb or not btn.get_active():
            return
        ok, msg = self.hw.write_tuning("SLOT", slot)
        if ok:
            self._toast(f"Switched to Setup Slot S_{slot}")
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

    def _run_ffb(self, kind: str) -> None:
        pct = max(1, min(100, self._current_ff_pct))
        if kind == "left":
            ok, msg = self.monitor.test_constant_nudge(-1, pct)
        elif kind == "right":
            ok, msg = self.monitor.test_constant_nudge(1, pct)
        else:
            ok, msg = self.monitor.test_sine_rumble(pct)
        if not ok:
            self._toast(msg)

    def _on_led_sweep(self, *_args) -> None:
        def _worker() -> None:
            ok, msg = self.hw.run_led_sweep()
            if not ok:
                GLib.idle_add(self._toast, msg)
        threading.Thread(target=_worker, daemon=True).start()

    def _on_two_pedal_toggled(self, btn: Gtk.ToggleButton) -> None:
        two = btn.get_active()
        btn.set_label("2-Pedal" if two else "3-Pedal")
        self._pedal_view.set_two_pedal(two)

    def _on_tel_toggled(self, _sw: Gtk.Switch, state: bool) -> bool:
        if state:
            ok, msg = self.telemetry.start()
            if not ok:
                self._toast(msg)
                self._tel_status_lbl.set_label(msg)
                return True
            self._tel_status_lbl.set_label("Waiting for Assetto Corsa / AC EVO / AC Rally / BeamNG...")
        else:
            self.telemetry.stop()
            self._tel_status_lbl.set_label("Telemetry paused")
        return False

    def _on_tel_display_changed(self, dd: Gtk.DropDown, _param) -> None:
        modes = ["mph", "kmh", "gear", "off"]
        idx = dd.get_selected()
        if 0 <= idx < len(modes):
            self.telemetry.display_mode = modes[idx]

    def _on_enable_permissions(self, *_args) -> None:
        def _worker() -> None:
            ok, msg = FanatecHardware.install_udev_rules()
            GLib.idle_add(self._after_enable_permissions, ok, msg)
        threading.Thread(target=_worker, daemon=True).start()

    def _after_enable_permissions(self, _ok: bool, msg: str) -> None:
        self._toast(msg)
        self._rescan_hardware(show_toast=False)

    def _rescan_hardware(self, show_toast: bool = False) -> None:
        info = self.hw.refresh()
        self._header_title.set_subtitle(info.base_name)
        self._ov_base_name.set_label(info.base_name)
        self._ov_base_fw.set_label(f"USB {info.usb_id or '—'}  •  Base FW {info.fw_base}")
        self._ov_rim_name.set_label(info.rim_name)
        self._ov_rim_fw.set_label(f"Rim ID {info.rim_id or '—'}  •  Rim FW {info.fw_rim}  •  {len(info.led_paths)} RGB LEDs")
        _set_picture_file(self._ov_rim_pic, info.rim_asset, 95, 68)

        self._side_base.set_label(info.base_name)
        self._side_rim.set_label(info.rim_name)

        self._mode_badge.remove_css_class("badge-ok")
        self._mode_badge.remove_css_class("badge-warn")
        if info.mode == "PC":
            self._mode_badge.set_label("PC MODE (RED)")
            self._mode_badge.add_css_class("badge-ok")
            self._compat_banner.set_revealed(False)
        elif info.mode == "COMP":
            self._mode_badge.set_label("COMP MODE (YELLOW)")
            self._mode_badge.add_css_class("badge-warn")
            self._compat_banner.set_title(
                "Wheelbase is in Compatibility Mode (Yellow LED) — tap the power button to switch to PC Mode (Red LED)"
            )
            self._compat_banner.set_revealed(True)
        elif info.mode == "XBOX":
            self._mode_badge.set_label("XBOX MODE (GREEN)")
            self._mode_badge.add_css_class("badge-warn")
            self._compat_banner.set_title(
                "Wheelbase is in Xbox Mode (Green LED) — tap the power button to switch to PC Mode (Red LED) for Linux"
            )
            self._compat_banner.set_revealed(True)
        elif info.mode == "PS":
            self._mode_badge.set_label("PS MODE (BLUE)")
            self._mode_badge.add_css_class("badge-warn")
            self._compat_banner.set_title(
                "Wheelbase is in PlayStation Mode (Blue LED) — tap the power button to switch to PC Mode (Red LED) for Linux"
            )
            self._compat_banner.set_revealed(True)
        elif info.mode == "NON_PC":
            self._mode_badge.set_label("NON-PC MODE")
            self._mode_badge.add_css_class("badge-warn")
            self._compat_banner.set_title(
                f"Fanatec wheelbase detected ({info.usb_id}) but not in PC Mode — tap the power button to switch to PC Mode (Red LED)"
            )
            self._compat_banner.set_revealed(True)
        else:
            self._mode_badge.set_label("DISCONNECTED")
            self._mode_badge.add_css_class("badge-warn")
            self._compat_banner.set_revealed(False)

        needs_perm = bool(info.hid_path) and info.mode == "PC" and (
            not info.tuning_writable or not info.leds_writable
        )
        self._perm_banner.set_revealed(needs_perm)

        rim_img_path = (ASSETS_DIR / info.rim_asset) if info.rim_asset else None
        self._wheel_view.set_image(rim_img_path)
        self._wheel_view_tab.set_image(rim_img_path)

        for asset, (card, badge) in self._garage_cards.items():
            is_cur = bool(info.rim_asset) and (asset == info.rim_asset) and bool(info.hid_path)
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

        # Always re-open evdev on hot-swap / rescan so new rim capabilities & buttons are picked up cleanly
        self._last_event_path = info.event_path or ""
        self.monitor.start(info.event_path)

        self._load_tuning_into_ui()
        self._last_rim_sig = f"{info.mode}:{info.usb_id}:{info.rim_id}:{info.rim_name}:{info.event_path}"
        if show_toast:
            self._toast(f"Detected: {info.rim_name}" if info.hid_path else f"Mode: {info.mode}")

    def _poll_hotswap(self) -> bool:
        info = self.hw.refresh()
        sig = f"{info.mode}:{info.usb_id}:{info.rim_id}:{info.rim_name}:{info.event_path}"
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

    def _poll_inputs(self) -> bool:
        st = self.monitor.snapshot()
        self._wheel_view.set_angle(st.steering_norm, self.hw.info.range_deg)
        self._wheel_view_tab.set_angle(st.steering_norm, self.hw.info.range_deg)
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

        # Update live sim telemetry status readout
        tst = self.telemetry.snapshot()
        if tst.active and tst.receiving:
            mph = int(round(tst.speed_ms * 2.23694))
            kmh = int(round(tst.speed_ms * 3.6))
            gear_s = "R" if tst.gear == 0 else ("N" if tst.gear == 1 else str(tst.gear - 1))
            src = f" ({tst.source_name})" if tst.source_name else ""
            badges: List[str] = []
            flag_names = {1: "BLUE FLAG", 2: "YELLOW FLAG", 3: "BLACK FLAG", 4: "WHITE FLAG", 5: "CHECKERED", 6: "PENALTY"}
            if tst.track_flag in flag_names:
                badges.append(flag_names[tst.track_flag])
            if tst.pit_limiter:
                badges.append("PIT LIMITER")
            if tst.drs_enabled:
                badges.append("DRS OPEN")
            elif tst.drs_available:
                badges.append("DRS AVAIL")
            if tst.lockup_fl or tst.lockup_fr:
                badges.append("LOCKUP")
            badge_s = f"  •  {' | '.join(badges)}" if badges else ""
            self._tel_status_lbl.set_label(
                f"LIVE{src}  •  {int(tst.rpm):,}/{int(tst.max_rpm):,} RPM  •  {mph} MPH ({kmh} KM/H)  •  Gear {gear_s}{badge_s}"
            )
        elif tst.active:
            self._tel_status_lbl.set_label("Waiting for Assetto Corsa / AC EVO / AC Rally / BeamNG...")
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
