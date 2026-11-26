"""Real-time evdev input monitor (true 16-bit linear axes, 108 buttons, safe FFB test)."""

from __future__ import annotations

import select
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional, Set, Tuple

import evdev
from evdev import ecodes, ff


@dataclass
class InputState:
    steering_norm: float = 0.0      # -1.0 (full left) to +1.0 (full right)
    steering_raw: int = 32768
    accel: float = 0.0              # 0.0 to 1.0 linear
    accel_raw: int = 65535
    brake: float = 0.0              # 0.0 to 1.0 linear
    brake_raw: int = 65535
    clutch: float = 0.0             # 0.0 to 1.0 linear
    clutch_raw: int = 65535
    joy_x: float = 0.0              # -1.0 to +1.0
    joy_y: float = 0.0              # -1.0 to +1.0
    hat_x: int = 0                  # -1, 0, +1
    hat_y: int = 0                  # -1, 0, +1
    funky_press: bool = False       # FunkySwitch center push button
    handbrake: float = 0.0          # 0.0 to 1.0
    pressed_buttons: Set[int] = field(default_factory=set)
    button_codes: list[int] = field(default_factory=list)
    last_button_label: str = "Press any button, paddle, or rotary dial..."
    recent_events: Deque[str] = field(default_factory=lambda: deque(maxlen=12))
    connected: bool = False


class InputMonitor:
    """Reads Fanatec evdev events in a background thread and provides safe FFB tests."""

    def __init__(self) -> None:
        self.state = InputState()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._device_path: Optional[str] = None
        self._dev: Optional[evdev.InputDevice] = None
        self._thread: Optional[threading.Thread] = None
        self._axis_ranges: Dict[int, Tuple[int, int]] = {}
        self._active_ff_ids: list[int] = []
        self._ff_lock = threading.Lock()

    def start(self, event_path: Optional[str]) -> None:
        self.stop()
        self._device_path = event_path
        if not event_path:
            with self._lock:
                self.state.connected = False
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self.stop_all_ffb()
        if self._dev:
            try:
                self._dev.close()
            except Exception:
                pass
            self._dev = None

    def snapshot(self) -> InputState:
        with self._lock:
            return InputState(
                steering_norm=self.state.steering_norm,
                steering_raw=self.state.steering_raw,
                accel=self.state.accel,
                accel_raw=self.state.accel_raw,
                brake=self.state.brake,
                brake_raw=self.state.brake_raw,
                clutch=self.state.clutch,
                clutch_raw=self.state.clutch_raw,
                joy_x=self.state.joy_x,
                joy_y=self.state.joy_y,
                hat_x=self.state.hat_x,
                hat_y=self.state.hat_y,
                funky_press=self.state.funky_press,
                handbrake=self.state.handbrake,
                pressed_buttons=set(self.state.pressed_buttons),
                button_codes=list(self.state.button_codes),
                last_button_label=self.state.last_button_label,
                recent_events=deque(self.state.recent_events, maxlen=12),
                connected=self.state.connected,
            )

    def _norm(self, code: int, value: int, invert: bool = False) -> float:
        lo, hi = self._axis_ranges.get(code, (0, 65535))
        span = hi - lo
        if span <= 0:
            return 0.0
        pct = max(0.0, min(1.0, (value - lo) / span))
        return (1.0 - pct) if invert else pct

    def _norm_signed(self, code: int, value: int) -> float:
        lo, hi = self._axis_ranges.get(code, (0, 65535))
        span = hi - lo
        if span <= 0:
            return 0.0
        return max(-1.0, min(1.0, ((value - lo) / span) * 2.0 - 1.0))

    def _apply_abs(self, code: int, value: int) -> None:
        if code == ecodes.ABS_X:
            self.state.steering_raw = value
            self.state.steering_norm = self._norm_signed(code, value)
        elif code == ecodes.ABS_Z:
            # hid-fanatecff maps Accelerator (Gas) to ABS_Z
            self.state.accel_raw = value
            self.state.accel = self._norm(code, value, invert=True)
        elif code == ecodes.ABS_RZ:
            # hid-fanatecff maps Brake to ABS_RZ
            self.state.brake_raw = value
            self.state.brake = self._norm(code, value, invert=True)
        elif code == ecodes.ABS_Y:
            # hid-fanatecff maps Clutch to ABS_Y
            self.state.clutch_raw = value
            self.state.clutch = self._norm(code, value, invert=True)
        elif code == ecodes.ABS_RX:
            # Negate X so moving left moves left on screen
            self.state.joy_x = -self._norm_signed(code, value)
        elif code == ecodes.ABS_RY:
            self.state.joy_y = self._norm_signed(code, value)
        elif code == ecodes.ABS_HAT0X:
            self.state.hat_x = int(value)
        elif code == ecodes.ABS_HAT0Y:
            self.state.hat_y = int(value)
        elif code == ecodes.ABS_THROTTLE:
            self.state.handbrake = self._norm(code, value, invert=True)

    def _run(self) -> None:
        if not self._device_path:
            return
        try:
            dev = evdev.InputDevice(self._device_path)
            self._dev = dev
        except OSError:
            with self._lock:
                self.state.connected = False
            return

        caps = dev.capabilities()
        btn_codes = sorted(caps.get(ecodes.EV_KEY, []))
        abs_caps = caps.get(ecodes.EV_ABS, [])

        with self._lock:
            self.state.connected = True
            self.state.pressed_buttons.clear()
            self.state.hat_x = 0
            self.state.hat_y = 0
            self.state.funky_press = False
            self.state.button_codes = btn_codes
            for code, absinfo in abs_caps:
                self._axis_ranges[code] = (absinfo.min, absinfo.max)
                self._apply_abs(code, absinfo.value)

        code_to_num = {c: idx + 1 for idx, c in enumerate(btn_codes)}

        while not self._stop.is_set():
            try:
                r, _, _ = select.select([dev.fd], [], [], 0.1)
                if not r:
                    continue
                for event in dev.read():
                    if event.type == ecodes.EV_ABS:
                        with self._lock:
                            self._apply_abs(event.code, event.value)
                    elif event.type == ecodes.EV_KEY:
                        bnum = code_to_num.get(event.code, event.code)
                        bname = ecodes.BTN.get(event.code, f"KEY_{event.code}")
                        if isinstance(bname, list):
                            bname = bname[0]
                        with self._lock:
                            if event.value:
                                self.state.pressed_buttons.add(event.code)
                                label = f"Button #{bnum} ({bname})"
                                self.state.last_button_label = label
                                ts = time.strftime("%H:%M:%S")
                                self.state.recent_events.appendleft(f"[{ts}] {label}")
                            else:
                                self.state.pressed_buttons.discard(event.code)
                            # FunkySwitch center press is typically Button #25 on Formula V2 / Fanatec rims
                            if bnum == 25:
                                self.state.funky_press = bool(event.value)
                            # Also mirror standard DPAD keycodes onto hat_x / hat_y (used by some CSL rims)
                            if event.code == ecodes.BTN_DPAD_UP:
                                self.state.hat_y = -1 if event.value else 0
                            elif event.code == ecodes.BTN_DPAD_DOWN:
                                self.state.hat_y = 1 if event.value else 0
                            elif event.code == ecodes.BTN_DPAD_LEFT:
                                self.state.hat_x = -1 if event.value else 0
                            elif event.code == ecodes.BTN_DPAD_RIGHT:
                                self.state.hat_x = 1 if event.value else 0
            except OSError:
                with self._lock:
                    self.state.connected = False
                break

    # --- Safe Force Feedback Testing (strictly torque-capped) ---

    def stop_all_ffb(self) -> None:
        with self._ff_lock:
            if not self._dev:
                self._active_ff_ids.clear()
                return
            for eid in list(self._active_ff_ids):
                try:
                    self._dev.write(ecodes.EV_FF, eid, 0)
                    self._dev.erase_effect(eid)
                except OSError:
                    pass
            self._active_ff_ids.clear()

    def _play_effect(self, effect: ff.Effect, duration_s: float) -> tuple[bool, str]:
        if not self._dev:
            return False, "Wheel input device not connected"
        self.stop_all_ffb()
        try:
            with self._ff_lock:
                eid = self._dev.upload_effect(effect)
                self._active_ff_ids.append(eid)
                self._dev.write(ecodes.EV_FF, eid, 1)

            def _cleanup() -> None:
                time.sleep(duration_s + 0.08)
                self.stop_all_ffb()

            threading.Thread(target=_cleanup, daemon=True).start()
            return True, "Playing FFB test"
        except OSError as exc:
            return False, f"FFB test failed: {exc}"

    def test_constant_nudge(self, direction: int, strength_pct: int = 25) -> tuple[bool, str]:
        """Smooth ramped left/right constant-force test scaled safely from FF %."""
        pct = max(1, min(100, strength_pct))
        # Scale test pulse to 45% of FF with smooth ramp-in/fade-out so it feels firm without snapping
        level = int(32767 * (pct / 100.0) * 0.45) * (1 if direction >= 0 else -1)
        const = ff.Constant(level=level, envelope=ff.Envelope(90, 0, 110, 0))
        effect = ff.Effect(
            ecodes.FF_CONSTANT,
            -1,
            0x4000,
            ff.Trigger(0, 0),
            ff.Replay(240, 0),
            ff.EffectType(ff_constant_effect=const),
        )
        return self._play_effect(effect, 0.28)

    def test_sine_rumble(self, strength_pct: int = 25) -> tuple[bool, str]:
        """Crisp high-frequency (~42 Hz) sine vibration test (1% to 100%)."""
        pct = max(1, min(100, strength_pct))
        mag = int(32767 * (pct / 100.0))
        periodic = ff.Periodic(
            waveform=ecodes.FF_SINE,
            period=24,  # ~42 Hz: rapid, tight micro-vibrations without wide wheel throw
            magnitude=mag,
            offset=0,
            phase=0,
            envelope=ff.Envelope(40, 0, 80, 0),
        )
        effect = ff.Effect(
            ecodes.FF_PERIODIC,
            -1,
            0x4000,
            ff.Trigger(0, 0),
            ff.Replay(450, 0),
            ff.EffectType(ff_periodic_effect=periodic),
        )
        return self._play_effect(effect, 0.50)
