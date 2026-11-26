"""Fanatec hardware discovery, sysfs tuning, hot-swap rim detection, and LED control."""

from __future__ import annotations

import glob
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

WHEELBASE_NAMES = {
    "0eb7:0001": "ClubSport Wheel Base V2",
    "0eb7:0004": "ClubSport Wheel Base V2.5 (or Compatibility Mode)",
    "0eb7:0005": "CSL Elite Wheel Base (PS4)",
    "0eb7:0006": "Podium Wheel Base DD1",
    "0eb7:0007": "Podium Wheel Base DD2",
    "0eb7:0011": "CSL Elite Wheel Base V1.1",
    "0eb7:0020": "ClubSport DD / CSL DD (PC Mode)",
    "0eb7:0197": "ClubSport DD / DD+ (PC Mode)",
    "0eb7:0e03": "CSL Elite Wheel Base",
}

# Tuning parameter metadata: (key, label, description, min, max, step, unit)
TUNING_SPECS = [
    ("SEN", "Steering Range (SEN)", "Maximum wheel rotation angle in degrees (2530 = AUTO)", 90, 2530, 10, "°"),
    ("FF", "Force Feedback Strength (FF)", "Overall motor torque ceiling", 0, 100, 1, "%"),
    ("NDP", "Natural Damper (NDP)", "Adds mechanical damping to reduce oscillation", 0, 100, 1, "%"),
    ("NFR", "Natural Friction (NFR)", "Simulates steering rack mechanical friction", 0, 100, 1, "%"),
    ("NIN", "Natural Inertia (NIN)", "Adds virtual weight/inertia to the wheel", 0, 100, 1, "%"),
    ("INT", "FFB Interpolation Filter (INT)", "Smooths raw FFB steps (0 = Off, higher = smoother)", 0, 20, 1, ""),
    ("FEI", "Force Effect Intensity (FEI)", "Sharpness of abrupt impacts like curbs and bumps", 0, 100, 10, "%"),
    ("FOR", "Force Effect Strength (FOR)", "Scales game constant force effects", 0, 120, 10, "%"),
    ("SPR", "Spring Effect Strength (SPR)", "Scales game spring/centering effects", 0, 120, 10, "%"),
    ("DPR", "Damper Effect Strength (DPR)", "Scales game damper effects", 0, 120, 10, "%"),
    ("FUL", "FullForce Intensity (FUL)", "High-frequency tactile vibration on ClubSport DD", 0, 100, 1, "%"),
    ("brF", "Brake Force (brF)", "Load-cell / brake sensitivity threshold", 0, 100, 1, "%"),
    ("BLI", "Brake Level Indicator (BLI)", "Brake % to trigger wheel rumble/LED (101 = Off)", 0, 101, 1, "%"),
    ("SHO", "Shock / Vibration (SHO)", "Rumble motor strength in rim/pedals", 0, 100, 10, "%"),
]

UDEV_RULE_CONTENT = """# Fanatec Control Linux - allow non-root users to read/write Fanatec tuning menu & LEDs
SUBSYSTEM=="ftec_tuning", ACTION=="add|change", RUN+="/bin/sh -c 'chmod 666 /sys%p/advanced_mode /sys%p/CENTER /sys%p/RESET /sys%p/SLOT /sys%p/SEN /sys%p/FF /sys%p/SHO /sys%p/BLI /sys%p/DRI /sys%p/FOR /sys%p/SPR /sys%p/DPR /sys%p/NDP /sys%p/NFR /sys%p/brF /sys%p/FEI /sys%p/INT /sys%p/NIN /sys%p/FUL /sys%p/FFS /sys%p/ACP 2>/dev/null || true'"
SUBSYSTEM=="leds", KERNEL=="0003:0EB7:*", ACTION=="add|change", RUN+="/bin/sh -c 'chmod 666 /sys%p/brightness /sys%p/multi_intensity 2>/dev/null || true'"
SUBSYSTEM=="hid", DRIVER=="fanatec", ACTION=="add|change", RUN+="/bin/sh -c 'chmod 666 /sys%p/range /sys%p/display /sys%p/load /sys%p/rumble 2>/dev/null || true'"
"""


def _read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return default


def match_rim_asset(rim_name: str, rim_id: str) -> str:
    """Return the PNG filename best matching the attached Fanatec steering wheel, or '' for generic."""
    name_l = rim_name.lower().strip()
    if not name_l or "no steering wheel" in name_l or rim_id in ("", "0"):
        return ""
    if "formula" in name_l or rim_id == "10":
        return "wheel_formula_v2.png"
    if "flat" in name_l or "universal hub" in name_l or "podium hub" in name_l or rim_id == "21":
        return "wheel_flat2_v2.png"
    if "p1" in name_l or "csl" in name_l:
        return "wheel_csl_p1_v2.png"
    return ""


def _detect_raw_fanatec_usb() -> tuple[str, str, str]:
    """Scan /sys/bus/usb/devices for any Fanatec (0eb7) device, even in Xbox/PS mode.
    Returns (usb_id, mode, product_name) where mode is XBOX, PS, COMP, PC, or ''.
    """
    usb_root = Path("/sys/bus/usb/devices")
    if not usb_root.exists():
        return "", "", ""
    for dev in sorted(usb_root.iterdir()):
        vid_f = dev / "idVendor"
        pid_f = dev / "idProduct"
        if not vid_f.exists() or not pid_f.exists():
            continue
        vid = _read_text(vid_f).lower()
        if vid != "0eb7":
            continue
        pid = _read_text(pid_f).lower()
        usb_id = f"{vid}:{pid}"
        product = _read_text(dev / "product", "Fanatec Wheelbase")
        prod_l = product.lower()

        # Check USB interface classes for Xbox GIP (vendor-specific class 0xff, subclass 0x47)
        is_xbox_if = False
        for iface in dev.glob(f"{dev.name}:*"):
            icls = _read_text(iface / "bInterfaceClass").lower()
            isub = _read_text(iface / "bInterfaceSubClass").lower()
            if icls == "ff" and isub in ("47", "5d"):
                is_xbox_if = True
                break

        if is_xbox_if or "xbox" in prod_l or pid in ("0024", "000e", "0e04", "0198"):
            return usb_id, "XBOX", product
        if "playstation" in prod_l or "ps4" in prod_l or "ps5" in prod_l or pid in ("0021", "0025", "0005"):
            return usb_id, "PS", product
        if pid == "0004":
            return usb_id, "COMP", product
        return usb_id, "NON_PC", product
    return "", "", ""


@dataclass
class FanatecDeviceInfo:
    hid_path: Optional[Path] = None
    tuning_path: Optional[Path] = None
    wheel_path: Optional[Path] = None
    event_path: Optional[str] = None
    usb_id: str = ""
    base_name: str = "No Fanatec Wheelbase Detected"
    rim_name: str = "No Steering Wheel Attached"
    rim_id: str = ""
    rim_asset: str = ""
    fw_base: str = "—"
    fw_rim: str = "—"
    range_deg: int = 900
    tuning_writable: bool = False
    leds_writable: bool = True
    has_tuning: bool = False
    is_compat_mode: bool = False
    mode: str = "OFFLINE"  # PC, COMP, XBOX, PS, NON_PC, OFFLINE
    led_paths: List[Path] = field(default_factory=list)


class FanatecHardware:
    """Interfaces with Linux hid-fanatecff sysfs nodes."""

    def __init__(self) -> None:
        self.info = FanatecDeviceInfo()
        self.refresh()

    def refresh(self) -> FanatecDeviceInfo:
        info = FanatecDeviceInfo()
        driver_dir = Path("/sys/bus/hid/drivers/fanatec")
        if not driver_dir.exists():
            self.info = info
            return info

        # Find the primary HID interface (the one with 'input' or 'range')
        hid_candidates = sorted(
            p for p in driver_dir.iterdir()
            if p.name.startswith("0003:0EB7:") and p.is_dir()
        )
        primary: Optional[Path] = None
        for cand in hid_candidates:
            if (cand / "input").exists() or (cand / "range").exists():
                primary = cand
                break
        if primary is None and hid_candidates:
            primary = hid_candidates[0]

        if primary is None:
            # Check raw USB bus so we can detect Xbox Mode, PlayStation Mode, etc.
            raw_id, raw_mode, raw_prod = _detect_raw_fanatec_usb()
            if raw_id:
                info.usb_id = raw_id
                info.mode = raw_mode
                info.base_name = raw_prod or f"Fanatec Wheelbase ({raw_id})"
            else:
                info.mode = "OFFLINE"
            self.info = info
            return info

        info.hid_path = primary
        parts = primary.name.split(":")
        if len(parts) >= 3:
            vid = parts[1].lower()
            pid = parts[2].split(".")[0].lower()
            info.usb_id = f"{vid}:{pid}"
            info.base_name = WHEELBASE_NAMES.get(info.usb_id, f"Fanatec Wheelbase ({info.usb_id})")
            info.is_compat_mode = (info.usb_id == "0eb7:0004")
            info.mode = "COMP" if info.is_compat_mode else "PC"

        info.fw_base = _read_text(primary / "fw_version", "—")
        info.fw_rim = _read_text(primary / "fw_version_rim", "—")
        info.rim_id = _read_text(primary / "rim_id", "")

        # Attached wheel name & LEDs (both RGB and single-color / RPM light bars)
        wheel_dirs = list((primary / "ftec_wheel").glob("*")) if (primary / "ftec_wheel").exists() else []
        led_set: dict[str, Path] = {}
        if wheel_dirs:
            wdir = wheel_dirs[0]
            info.wheel_path = wdir
            info.rim_name = _read_text(wdir / "name", "Unknown Fanatec Rim")
            for p in sorted(wdir.iterdir()):
                if p.is_dir() and (p / "brightness").exists():
                    led_set[p.name] = p
        else:
            info.rim_name = "No Steering Wheel Attached"

        # Also pick up any Fanatec LEDs registered directly under /sys/class/leds/0003:0EB7:*
        leds_class = Path("/sys/class/leds")
        if leds_class.exists():
            for p in sorted(leds_class.glob("0003:0EB7:*")):
                if p.is_dir() and (p / "brightness").exists() and p.name not in led_set:
                    led_set[p.name] = p

        info.led_paths = list(led_set.values())
        if info.led_paths:
            info.leds_writable = all(os.access(p / "brightness", os.W_OK) for p in info.led_paths)

        info.rim_asset = match_rim_asset(info.rim_name, info.rim_id)

        # Event input device
        ev_matches = sorted(glob.glob(str(primary / "input" / "input*" / "event*")))
        if ev_matches:
            info.event_path = f"/dev/input/{Path(ev_matches[0]).name}"

        # Tuning menu sysfs (check both /sys/class/ftec_tuning and device-local ftec_tuning)
        tuning_class = Path("/sys/class/ftec_tuning")
        t_entries = []
        try:
            if tuning_class.exists():
                t_entries = [p for p in tuning_class.iterdir() if p.is_dir()]
        except PermissionError:
            t_entries = []
        if not t_entries and (primary / "ftec_tuning").exists():
            try:
                t_entries = [p for p in (primary / "ftec_tuning").iterdir() if p.is_dir()]
            except PermissionError:
                t_entries = []
        if t_entries:
            info.tuning_path = t_entries[0]
            info.has_tuning = True
            sen_path = info.tuning_path / "SEN"
            info.tuning_writable = os.access(sen_path, os.W_OK) if sen_path.exists() else False

        # Current range
        sen_val = self.read_tuning("SEN", info.tuning_path)
        if sen_val is not None and sen_val > 0:
            info.range_deg = 1080 if sen_val >= 2520 else sen_val
        else:
            r_str = _read_text(primary / "range", "900")
            try:
                info.range_deg = int(r_str)
            except ValueError:
                info.range_deg = 900

        self.info = info
        return info

    def read_tuning(self, key: str, tuning_path: Optional[Path] = None) -> Optional[int]:
        tpath = tuning_path or self.info.tuning_path
        if not tpath:
            return None
        f = tpath / key
        if not f.exists():
            return None
        txt = _read_text(f, "")
        try:
            return int(txt)
        except ValueError:
            return None

    def read_all_tuning(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        if not self.info.tuning_path:
            return out
        keys = [s[0] for s in TUNING_SPECS] + ["SLOT", "FFS", "ACP", "advanced_mode"]
        for k in keys:
            v = self.read_tuning(k)
            if v is not None:
                out[k] = v
        return out

    def write_tuning(self, key: str, value: int) -> tuple[bool, str]:
        if not self.info.tuning_path:
            # Fallback for SEN -> hid range
            if key == "SEN" and self.info.hid_path and (self.info.hid_path / "range").exists():
                try:
                    (self.info.hid_path / "range").write_text(str(value), encoding="utf-8")
                    self.info.range_deg = value
                    return True, "OK"
                except OSError as exc:
                    return False, str(exc)
            return False, "Tuning menu not available (switch wheelbase to Red PC Mode)"

        target = self.info.tuning_path / key
        if not target.exists():
            return False, f"Parameter {key} not supported on this wheelbase"
        try:
            target.write_text(str(value), encoding="utf-8")
            if key == "SEN":
                self.info.range_deg = 1080 if value >= 2520 else value
            return True, "OK"
        except PermissionError:
            return False, "Permission denied — click 'Enable Tuning Permissions' above"
        except OSError as exc:
            return False, str(exc)

    def trigger_action(self, action: str) -> tuple[bool, str]:
        """Trigger write-only sysfs actions like CENTER or RESET."""
        return self.write_tuning(action, 1)

    def set_led_rgb(self, led_path: Path, r: int, g: int, b: int, on: bool = True) -> bool:
        try:
            mi = led_path / "multi_intensity"
            br = led_path / "brightness"
            max_br_txt = _read_text(led_path / "max_brightness", "255")
            try:
                max_br = max(1, int(max_br_txt))
            except ValueError:
                max_br = 255

            if mi.exists():
                mmax_txt = _read_text(led_path / "multi_max_intensity", "255 255 255")
                parts = mmax_txt.split()
                try:
                    mmax = [max(1, int(x)) for x in parts[:3]]
                    if len(mmax) < 3:
                        mmax = [255, 255, 255]
                except ValueError:
                    mmax = [255, 255, 255]
                if on:
                    sr = min(mmax[0], int(round((r / 255.0) * mmax[0])))
                    sg = min(mmax[1], int(round((g / 255.0) * mmax[1])))
                    sb = min(mmax[2], int(round((b / 255.0) * mmax[2])))
                    mi.write_text(f"{sr} {sg} {sb}", encoding="utf-8")
                else:
                    mi.write_text("0 0 0", encoding="utf-8")

            if br.exists():
                br.write_text(str(max_br if on else 0), encoding="utf-8")
            return True
        except OSError:
            return False

    def set_display(self, value: Optional[int]) -> bool:
        """Write to the 3-digit 7-segment / OLED display sysfs file (None clears/blanks it)."""
        if not self.info.hid_path:
            return False
        disp = self.info.hid_path / "display"
        if not disp.exists():
            return False
        try:
            disp.write_text("\n" if value is None else str(value), encoding="utf-8")
            return True
        except OSError:
            return False

    def run_led_sweep(self) -> tuple[bool, str]:
        """Sweep all RPM/Flag/Light-Bar LEDs (RGB & mono) and test the 7-segment display."""
        has_display = bool(self.info.hid_path and (self.info.hid_path / "display").exists())
        if not self.info.led_paths and not has_display:
            return False, "No LEDs or 7-segment display detected on current wheel"

        rpm_leds = [p for p in self.info.led_paths if "FLAG" not in p.name.upper()]
        flag_leds = [p for p in self.info.led_paths if "FLAG" in p.name.upper()]

        colors = [
            (0, 255, 0), (0, 255, 0), (0, 255, 0),
            (255, 180, 0), (255, 180, 0), (255, 180, 0),
            (255, 0, 30), (255, 0, 30), (255, 0, 30),
        ]
        ok_any = False

        # Flicker display (works on 7-segment displays AND Formula V2 OLED)
        if has_display:
            if self.set_display(888):
                ok_any = True

        if len(rpm_leds) == 1:
            # Single-LED RevStripe (e.g. CSL P1 V2): cycle Green -> Yellow -> Red -> Blue -> White
            # Toggle brightness 0->max and separate display writes to avoid HID report collision
            stripe = rpm_leds[0]
            cycle = [
                ((0, 255, 0), 111),
                ((255, 255, 0), 333),
                ((255, 0, 0), 888),
                ((0, 0, 255), None),
                ((255, 255, 255), 888),
            ]
            for (r, g, b), dval in cycle:
                self.set_led_rgb(stripe, 0, 0, 0, False)
                time.sleep(0.03)
                if self.set_led_rgb(stripe, r, g, b, True):
                    ok_any = True
                time.sleep(0.18)
                if has_display:
                    self.set_display(dval)
                time.sleep(0.15)
        else:
            for i, p in enumerate(rpm_leds):
                r, g, b = colors[i % len(colors)]
                if self.set_led_rgb(p, r, g, b, True):
                    ok_any = True
                if has_display and i in (1, 3, 5, 7):
                    self.set_display(None if i in (1, 5) else 888)
                time.sleep(0.07)

            if has_display:
                if self.set_display(888):
                    ok_any = True

            for p in flag_leds:
                if self.set_led_rgb(p, 0, 140, 255, True):
                    ok_any = True
                time.sleep(0.05)

            if has_display:
                time.sleep(0.18)
                self.set_display(None)
                time.sleep(0.14)
                self.set_display(888)

        if not ok_any:
            return False, "Permission denied on LEDs — click 'Enable Permissions' at the top"

        time.sleep(0.45)
        for p in self.info.led_paths:
            self.set_led_rgb(p, 0, 0, 0, False)
        if has_display:
            self.set_display(None)
        return True, "LED & display test completed"

    @staticmethod
    def install_udev_rules() -> tuple[bool, str]:
        """Install udev rules via pkexec so tuning menu & LEDs are writable without root."""
        # Prefix with 99-z- so it runs AFTER /usr/lib/udev/rules.d/99-fanatec.rules (which sets 660 on LEDs)
        rule_path = "/etc/udev/rules.d/99-z-fanatec-control.rules"
        old_rule_path = "/etc/udev/rules.d/99-fanatec-tuning-perms.rules"
        cmd = (
            f"rm -f {old_rule_path}\n"
            f"cat << 'EOF' > {rule_path}\n"
            f"{UDEV_RULE_CONTENT}"
            f"EOF\n"
            f"chmod 755 /sys/class/ftec_tuning /sys/class/ftec_wheel /sys/bus/hid/drivers/fanatec/0003:* 2>/dev/null || true\n"
            f"chmod 755 /sys/class/ftec_tuning/* /sys/class/ftec_wheel/* 2>/dev/null || true\n"
            f"udevadm control --reload-rules\n"
            f"udevadm trigger --subsystem-match=ftec_tuning --subsystem-match=leds --subsystem-match=hid\n"
            f"udevadm settle --timeout=3 2>/dev/null || true\n"
            f"for d in /sys/class/ftec_tuning/*; do [ -d \"$d\" ] && find \"$d/\" -maxdepth 1 -type f -exec chmod 666 {{}} + 2>/dev/null || true; done\n"
            f"for d in /sys/class/leds/0003:0EB7:*; do [ -d \"$d\" ] && chmod 666 \"$d/brightness\" \"$d/multi_intensity\" 2>/dev/null || true; done\n"
            f"for d in /sys/bus/hid/drivers/fanatec/0003:*/ftec_wheel/*/0003:0EB7:*; do [ -d \"$d\" ] && chmod 666 \"$d/brightness\" \"$d/multi_intensity\" 2>/dev/null || true; done\n"
        )
        try:
            res = subprocess.run(
                ["pkexec", "sh", "-c", cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if res.returncode == 0:
                return True, "Permissions enabled! Tuning sliders & LEDs are now live."
            return False, res.stderr.strip() or "Authorization cancelled"
        except FileNotFoundError:
            return False, "pkexec not found — run install.sh with sudo"
        except Exception as exc:
            return False, str(exc)
