"""Sim telemetry UDP listener (Assetto Corsa, AC EVO, AC Rally, BeamNG.drive) -> Fanatec RPM/Flag LEDs & OLED display."""

from __future__ import annotations

import os
import shutil
import socket
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

from .hardware import FanatecHardware

BRIDGE_EXE = Path(__file__).resolve().parent.parent / "bridge" / "ac_shm_bridge.exe"
AC_PROC_MARKERS = ("acs.exe", "AssettoCorsaEVO.exe", "acr.exe")

# Standard LFS / BeamNG OutGauge struct (92 bytes; optional 4-byte id = 96 bytes)
OUTGAUGE_FMT = "<I4sH2B7f2I3f16s16s"
OUTGAUGE_SIZE = struct.calcsize(OUTGAUGE_FMT)

# OutGauge dash/showLights bitmasks
DL_SHIFT = 0x0001
DL_TC = 0x0010
DL_SIGNAL_L = 0x0020
DL_SIGNAL_R = 0x0040
DL_ABS = 0x0400

# Extended F1 flags packed into OutGauge flags field by ac_shm_bridge (AC1)
F1_FLAG_MASK = 0x000F  # 1=BLUE, 2=YELLOW, 3=BLACK, 4=WHITE, 5=CHECKERED, 6=PENALTY
F1_PIT_LIMITER = 0x0010
F1_DRS_AVAILABLE = 0x0020
F1_DRS_ENABLED = 0x0040
F1_LOCKUP_FL = 0x0080
F1_LOCKUP_FR = 0x0100


@dataclass
class TelemetryState:
    active: bool = False
    receiving: bool = False
    source_name: str = ""
    rpm: float = 0.0
    max_rpm: float = 7000.0
    speed_ms: float = 0.0
    gear: int = 1  # 0=R, 1=N, 2=1st, ...
    shift: bool = False
    abs_on: bool = False
    tc_on: bool = False
    sig_l: bool = False
    sig_r: bool = False
    track_flag: int = 0
    pit_limiter: bool = False
    drs_available: bool = False
    drs_enabled: bool = False
    lockup_fl: bool = False
    lockup_fr: bool = False
    last_packet_ts: float = 0.0


class BeamNGTelemetry:
    """Listens for OutGauge UDP packets (BeamNG, AC, AC EVO, AC Rally) and drives Fanatec LEDs & display."""

    def __init__(self, hw: FanatecHardware, port: int = 4444) -> None:
        self.hw = hw
        self.port = port
        self.display_mode = "mph"  # "mph", "kmh", "gear", "off"
        self.max_rpm_override: int = 0  # 0 = Auto (exact maxRpm from AC1 static SHM, or auto-learn)

        self.state = TelemetryState()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._bridge_thread: Optional[threading.Thread] = None
        self._bridge_proc: Optional[subprocess.Popen] = None
        self._attached_pid: Optional[str] = None
        self._sock: Optional[socket.socket] = None

        self._last_car = ""
        self._learned_max_rpm = 6800.0
        self._last_led_state: Dict[str, Tuple[int, int, int, bool]] = {}
        self._last_disp_val: Optional[int] = -9999

    def start(self) -> tuple[bool, str]:
        if self._thread and self._thread.is_alive():
            return True, f"Listening on UDP 127.0.0.1:{self.port}"
        self._stop.clear()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", self.port))
            sock.settimeout(0.2)
            self._sock = sock
        except OSError as exc:
            return False, f"Could not bind UDP port {self.port}: {exc}"

        with self._lock:
            self.state.active = True
            self.state.receiving = False

        self._last_led_state.clear()
        self._last_disp_val = -9999
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._bridge_thread = threading.Thread(target=self._watch_proton_games, daemon=True)
        self._bridge_thread.start()
        return True, f"Listening for Sim Telemetry on UDP {self.port}"

    def stop(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._bridge_proc and self._bridge_proc.poll() is None:
            try:
                self._bridge_proc.terminate()
            except OSError:
                pass
        self._bridge_proc = None
        self._attached_pid = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        if self._bridge_thread and self._bridge_thread.is_alive():
            self._bridge_thread.join(timeout=1.0)
        with self._lock:
            self.state.active = False
            self.state.receiving = False
            self.state.source_name = ""
        self._clear_outputs()

    def snapshot(self) -> TelemetryState:
        with self._lock:
            return TelemetryState(
                active=self.state.active,
                receiving=self.state.receiving,
                source_name=self.state.source_name,
                rpm=self.state.rpm,
                max_rpm=self.state.max_rpm,
                speed_ms=self.state.speed_ms,
                gear=self.state.gear,
                shift=self.state.shift,
                abs_on=self.state.abs_on,
                tc_on=self.state.tc_on,
                sig_l=self.state.sig_l,
                sig_r=self.state.sig_r,
                track_flag=self.state.track_flag,
                pit_limiter=self.state.pit_limiter,
                drs_available=self.state.drs_available,
                drs_enabled=self.state.drs_enabled,
                lockup_fl=self.state.lockup_fl,
                lockup_fr=self.state.lockup_fr,
                last_packet_ts=self.state.last_packet_ts,
            )

    def _clear_outputs(self) -> None:
        for p in self.hw.info.led_paths:
            self.hw.set_led_rgb(p, 0, 0, 0, False)
        self.hw.set_display(None)
        self._last_led_state.clear()
        self._last_disp_val = -9999

    def _set_led_cached(self, path, r: int, g: int, b: int, on: bool) -> None:
        key = path.name
        val = (r, g, b, on)
        if self._last_led_state.get(key) == val:
            return
        if self.hw.set_led_rgb(path, r, g, b, on):
            self._last_led_state[key] = val

    def _update_hardware(self, st: TelemetryState, now: float) -> None:
        info = self.hw.info
        if not info.hid_path:
            return

        rpm_leds = [p for p in info.led_paths if "FLAG" not in p.name.upper()]
        flag_leds = [p for p in info.led_paths if "FLAG" in p.name.upper()]
        is_f1_ac = st.source_name == "Assetto Corsa"

        # Multi-LED RPM bar (e.g. Formula V2 9 RGB LEDs)
        if len(rpm_leds) > 1:
            n = len(rpm_leds)
            max_rpm = float(self.max_rpm_override) if self.max_rpm_override > 0 else st.max_rpm
            blink_fast = int(now * 14) % 2 == 0
            pit_phase = int(now * 6) % 2

            if st.pit_limiter:
                # Real F1 Pit Limiter chase: alternating Blue & Amber LEDs
                for i, p in enumerate(rpm_leds):
                    if (i + pit_phase) % 2 == 0:
                        self._set_led_cached(p, 0, 120, 255, True)
                    else:
                        self._set_led_cached(p, 255, 160, 0, True)
            else:
                # F1 / AC uses authentic 65% -> 96.5% rev band; other sims use 45% -> 96%
                lo_rpm = max_rpm * (0.65 if is_f1_ac else 0.45)
                hi_rpm = max_rpm * (0.965 if is_f1_ac else 0.96)
                pct = max(0.0, min(1.0, (st.rpm - lo_rpm) / max(100.0, hi_rpm - lo_rpm)))
                at_redline = st.shift or pct >= 0.985

                if is_f1_ac:
                    # Authentic Formula 1 / Formula V2 rev strip: 3 Green -> 3 Red -> 3 Blue
                    colors = [
                        (0, 255, 0), (0, 255, 0), (0, 255, 0),
                        (255, 15, 0), (255, 15, 0), (255, 15, 0),
                        (0, 90, 255), (0, 90, 255), (0, 90, 255),
                    ]
                else:
                    colors = [
                        (0, 255, 0), (0, 255, 0), (0, 255, 0),
                        (255, 190, 0), (255, 190, 0), (255, 190, 0),
                        (255, 0, 20), (255, 0, 20), (255, 0, 20),
                    ]
                lit_count = int(round(pct * n))
                for i, p in enumerate(rpm_leds):
                    if at_redline:
                        if blink_fast:
                            self._set_led_cached(p, 0, 140, 255, True)
                        else:
                            self._set_led_cached(p, 0, 0, 0, False)
                    elif i < lit_count:
                        r, g, b = colors[i % len(colors)]
                        self._set_led_cached(p, r, g, b, True)
                    else:
                        self._set_led_cached(p, 0, 0, 0, False)

        # Flag LEDs (Left/Right 3-LED strips on Formula V2)
        if flag_leds:
            l_flags = [p for p in flag_leds if "LFLAG" in p.name.upper()]
            r_flags = [p for p in flag_leds if "RFLAG" in p.name.upper()]
            blink_med = int(now * 8) % 2 == 0
            blink_fast = int(now * 14) % 2 == 0

            def _apply_side(side_leds, side_sig: bool, side_lockup: bool, is_left: bool) -> None:
                for idx, p in enumerate(side_leds):
                    # Priority 1: Live Track Flags (Blue / Yellow / Black / White / Checkered / Penalty)
                    if st.track_flag == 1:  # BLUE FLAG
                        self._set_led_cached(p, 0, 80, 255, blink_med)
                    elif st.track_flag == 2:  # YELLOW FLAG
                        self._set_led_cached(p, 255, 200, 0, blink_med)
                    elif st.track_flag in (3, 6):  # BLACK / PENALTY
                        self._set_led_cached(p, 255, 0, 0, blink_fast)
                    elif st.track_flag == 4:  # WHITE FLAG
                        self._set_led_cached(p, 255, 255, 255, True)
                    elif st.track_flag == 5:  # CHECKERED FLAG
                        if (idx + (1 if blink_med else 0)) % 2 == 0:
                            self._set_led_cached(p, 255, 255, 255, True)
                        else:
                            self._set_led_cached(p, 0, 255, 40, True)
                    # Priority 2: Pit Limiter alternating L/R Blue & Yellow
                    elif st.pit_limiter:
                        if blink_med == is_left:
                            self._set_led_cached(p, 0, 120, 255, True)
                        else:
                            self._set_led_cached(p, 255, 180, 0, True)
                    # Priority 3: Front Wheel Lockup under braking (left/right specific!)
                    elif side_lockup:
                        self._set_led_cached(p, 220, 245, 255, blink_fast)
                    # Priority 4: DRS Active (solid green) / DRS Available (blinking green top LED)
                    elif st.drs_enabled:
                        self._set_led_cached(p, 0, 255, 40, True)
                    elif st.drs_available and idx == 0:
                        self._set_led_cached(p, 0, 255, 40, blink_med)
                    # Priority 5: Shift flash
                    elif st.shift and blink_fast:
                        self._set_led_cached(p, 0, 120, 255, True)
                    # Priority 6: Turn signals (BeamNG)
                    elif side_sig and blink_med:
                        self._set_led_cached(p, 255, 160, 0, True)
                    # Priority 7: TC / ABS intervention
                    elif st.abs_on or st.tc_on:
                        self._set_led_cached(p, 255, 70, 0, True)
                    else:
                        self._set_led_cached(p, 0, 0, 0, False)

            _apply_side(l_flags, st.sig_l, st.lockup_fl, is_left=True)
            _apply_side(r_flags, st.sig_r, st.lockup_fr, is_left=False)

        # 3-digit 7-segment / OLED display
        disp_val: Optional[int]
        if self.display_mode == "mph":
            disp_val = min(999, max(0, int(round(st.speed_ms * 2.23694))))
        elif self.display_mode == "kmh":
            disp_val = min(999, max(0, int(round(st.speed_ms * 3.6))))
        elif self.display_mode == "gear":
            # OutGauge gear: 0=R, 1=N, 2=1st, ...
            disp_val = max(0, st.gear - 1) if st.gear >= 1 else 0
        else:
            disp_val = None

        if disp_val != self._last_disp_val:
            if self.hw.set_display(disp_val):
                self._last_disp_val = disp_val

    def _run(self) -> None:
        last_hw_update = 0.0
        cleared_idle = True

        while not self._stop.is_set() and self._sock:
            try:
                data, _addr = self._sock.recvfrom(256)
            except socket.timeout:
                now = time.monotonic()
                if not cleared_idle and (now - self.state.last_packet_ts) > 2.0:
                    with self._lock:
                        self.state.receiving = False
                    self._clear_outputs()
                    cleared_idle = True
                continue
            except OSError:
                break

            if len(data) < OUTGAUGE_SIZE:
                continue

            unpacked = struct.unpack(OUTGAUGE_FMT, data[:OUTGAUGE_SIZE])
            car = unpacked[1].decode("ascii", errors="ignore").strip("\x00 ")
            flags = unpacked[2]
            gear = unpacked[3]
            speed_ms = max(0.0, float(unpacked[5]))
            rpm = max(0.0, float(unpacked[6]))
            eng_temp = float(unpacked[8])
            show_lights = unpacked[13]

            if car == "AC1":
                src_name = "Assetto Corsa"
            elif car == "ACEV":
                src_name = "AC EVO"
            elif car == "ACRL":
                src_name = "AC Rally"
            else:
                src_name = "BeamNG"

            if car == "AC1" and 3000.0 <= eng_temp <= 25000.0:
                effective_max_rpm = eng_temp
                self._learned_max_rpm = eng_temp
            else:
                if car and car != self._last_car:
                    self._last_car = car
                    self._learned_max_rpm = max(6500.0, rpm * 1.15)
                elif rpm > self._learned_max_rpm:
                    self._learned_max_rpm = rpm
                effective_max_rpm = self._learned_max_rpm

            track_flag = (flags & F1_FLAG_MASK) if car == "AC1" else 0
            pit_limiter = bool(flags & F1_PIT_LIMITER) if car == "AC1" else False
            drs_available = bool(flags & F1_DRS_AVAILABLE) if car == "AC1" else False
            drs_enabled = bool(flags & F1_DRS_ENABLED) if car == "AC1" else False
            lockup_fl = bool(flags & F1_LOCKUP_FL) if car == "AC1" else False
            lockup_fr = bool(flags & F1_LOCKUP_FR) if car == "AC1" else False

            now = time.monotonic()
            with self._lock:
                self.state.receiving = True
                self.state.source_name = src_name
                self.state.rpm = rpm
                self.state.max_rpm = effective_max_rpm
                self.state.speed_ms = speed_ms
                self.state.gear = gear
                self.state.shift = bool(show_lights & DL_SHIFT)
                self.state.tc_on = bool(show_lights & DL_TC)
                self.state.abs_on = bool(show_lights & DL_ABS)
                self.state.sig_l = bool(show_lights & DL_SIGNAL_L)
                self.state.sig_r = bool(show_lights & DL_SIGNAL_R)
                self.state.track_flag = track_flag
                self.state.pit_limiter = pit_limiter
                self.state.drs_available = drs_available
                self.state.drs_enabled = drs_enabled
                self.state.lockup_fl = lockup_fl
                self.state.lockup_fr = lockup_fr
                self.state.last_packet_ts = now
                snap = TelemetryState(
                    active=True,
                    receiving=True,
                    source_name=src_name,
                    rpm=rpm,
                    max_rpm=effective_max_rpm,
                    speed_ms=speed_ms,
                    gear=gear,
                    shift=self.state.shift,
                    abs_on=self.state.abs_on,
                    tc_on=self.state.tc_on,
                    sig_l=self.state.sig_l,
                    sig_r=self.state.sig_r,
                    track_flag=track_flag,
                    pit_limiter=pit_limiter,
                    drs_available=drs_available,
                    drs_enabled=drs_enabled,
                    lockup_fl=lockup_fl,
                    lockup_fr=lockup_fr,
                    last_packet_ts=now,
                )

            cleared_idle = False
            if (now - last_hw_update) >= 0.035:  # ~28 Hz crisp F1 LED/display updates
                self._update_hardware(snap, now)
                last_hw_update = now

    def _find_ac_proton_process(self) -> Optional[Tuple[str, str, Dict[str, str]]]:
        """Scan /proc for running AC / AC EVO / AC Rally Proton processes and read their env."""
        proc_root = Path("/proc")
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmd = (entry / "cmdline").read_bytes().decode("utf-8", errors="ignore")
                matched = next((m for m in AC_PROC_MARKERS if m in cmd), None)
                if not matched:
                    continue
                raw_env = (entry / "environ").read_bytes().split(b"\x00")
                env: Dict[str, str] = {}
                for item in raw_env:
                    if b"=" in item:
                        k, v = item.split(b"=", 1)
                        env[k.decode("utf-8", errors="ignore")] = v.decode("utf-8", errors="ignore")
                if "WINEPREFIX" in env or "STEAM_COMPAT_DATA_PATH" in env:
                    return entry.name, matched, env
            except OSError:
                continue
        return None

    def _resolve_wine_bin(self, game_env: Dict[str, str]) -> Optional[str]:
        wine_bin = shutil.which("wine", path=game_env.get("PATH", "")) or shutil.which(
            "wine64", path=game_env.get("PATH", "")
        )
        if wine_bin:
            return wine_bin

        # Check Proton path recorded in the compatdata prefix version file
        compat_data = game_env.get("STEAM_COMPAT_DATA_PATH", "")
        if compat_data:
            ver_file = Path(compat_data) / "version"
            if ver_file.exists():
                ver = ver_file.read_text(encoding="utf-8", errors="ignore").strip()
                for base in (
                    Path.home() / ".local/share/Steam/compatibilitytools.d" / ver / "files/bin/wine",
                    Path.home() / ".local/share/Steam/steamapps/common" / ver / "files/bin/wine",
                ):
                    if base.exists():
                        return str(base)

        for p in (
            Path.home() / ".local/share/Steam/compatibilitytools.d/GE-Proton9-27/files/bin/wine",
            Path.home() / ".local/share/Steam/steamapps/common/Proton - Experimental/files/bin/wine",
            Path.home() / ".local/share/Steam/steamapps/common/Proton 11.0/files/bin/wine",
        ):
            if p.exists():
                return str(p)
        return None

    def _watch_proton_games(self) -> None:
        """Auto-attach ac_shm_bridge.exe inside AC / AC EVO / AC Rally's Proton prefix."""
        while not self._stop.is_set():
            if BRIDGE_EXE.exists():
                found = self._find_ac_proton_process()
                if found:
                    pid, marker, game_env = found
                    bridge_alive = self._bridge_proc is not None and self._bridge_proc.poll() is None
                    if pid != self._attached_pid or not bridge_alive:
                        wine_bin = self._resolve_wine_bin(game_env)
                        if wine_bin:
                            run_env = os.environ.copy()
                            for k in (
                                "WINEPREFIX",
                                "WINEESYNC",
                                "WINEFSYNC",
                                "WINESERVER",
                                "WINELOADER",
                                "LD_LIBRARY_PATH",
                                "PATH",
                            ):
                                if k in game_env:
                                    run_env[k] = game_env[k]
                            if "WINEPREFIX" not in run_env and "STEAM_COMPAT_DATA_PATH" in game_env:
                                run_env["WINEPREFIX"] = os.path.join(game_env["STEAM_COMPAT_DATA_PATH"], "pfx")
                            if "WINESERVER" not in run_env:
                                ws = Path(wine_bin).parent / "wineserver"
                                if ws.exists():
                                    run_env["WINESERVER"] = str(ws)
                            cmd_args = [wine_bin, str(BRIDGE_EXE), str(self.port)]
                            if marker == "acs.exe":
                                cmd_args.append("ac1")
                            try:
                                self._bridge_proc = subprocess.Popen(
                                    cmd_args,
                                    env=run_env,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                )
                                self._attached_pid = pid
                            except OSError:
                                pass
                else:
                    self._attached_pid = None
            self._stop.wait(2.5)
