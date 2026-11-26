# Fanatec Control Linux

A native **GTK4 + Libadwaita** control panel for Fanatec Direct Drive wheelbases, steering wheels, and pedals on Linux (built on top of the [`hid-fanatecff`](https://github.com/gotzl/hid-fanatecff) kernel driver).

## Features
- **Fanatec Control Panel–Inspired Dark UI:** Clean 5-tab layout (**Overview**, **Steering Wheel**, **Tuning Menu**, **Profiles**, **My Garage**).
- **Live Overview & Inputs:** Rotating steering wheel gauge with degree readout, **true 16-bit linear** pedal meters (with 2-Pedal / 3-Pedal toggle), live 2D Analog Joystick crosshair, FunkySwitch D-pad + center press, and a live 108-button & rotary dial matrix.
- **Hot-Swap Wheel Detection & Mode Detection:** Automatically detects hot-swapped Fanatec rims and detects **PC Mode (Red)**, **Compatibility Mode (Yellow)**, **Xbox Mode (Green)**, and **PlayStation Mode (Blue)** via USB.
- **Full Fanatec Tuning Menu (`/sys/class/ftec_tuning`):** Live sliders for `SEN`, `FF`, `FFS` (Linear/Peak), `NDP`, `NFR`, `NIN`, `INT`, `FEI`, `FOR`, `SPR`, `DPR`, `FUL` (FullForce), `brF`, `BLI`, `SHO`, hardware slots `S_1–S_5`, `CENTER`, and `RESET`.
- **1–100% Force Feedback & LED/Display Tester:** Test Left, Test Right, Test Rumble, Stop FFB (synced with your `FF` slider), plus RGB RPM/Flag LED sweep and 7-segment / OLED display flicker test.
- **Game Profiles:** Save, apply, and delete custom JSON profiles (includes starters for *BeamNG.drive*, *Formula / F1*, *GT3 / Track*, and *Drift / Rally*).

## Requirements
- Linux with the [`hid-fanatecff`](https://github.com/gotzl/hid-fanatecff) kernel driver (pre-installed on Bazzite)
- Python 3 with PyGObject (`GTK 4.0`, `Adw 1`) and `python-evdev`
- Wheelbase in **Red (PC Mode)** for full tuning-menu access

## Quick Start
```bash
./install.sh
python3 main.py
```

Click **Enable Permissions** in the top banner inside the app once to install `/etc/udev/rules.d/99-z-fanatec-control.rules` so live tuning sliders and RGB LEDs work without root.

---

## Adding Support for Another Fanatec Steering Wheel

Any Fanatec steering wheel supported by `hid-fanatecff` already works out of the box (using the generic wheel graphic). To add dedicated artwork and auto-detection for a new rim:

### 1. Find Your Wheel's `rim_id` and Driver Name
Attach the steering wheel to your wheelbase in **PC Mode (Red LED)** and run:
```bash
BASE=$(ls -d /sys/bus/hid/drivers/fanatec/0003:* | head -n 1)
echo "rim_id: $(cat "$BASE/rim_id")"
echo "name:   $(cat "$BASE/ftec_wheel/"*/name)"
```
For example:
- ClubSport Formula V2: `rim_id: 10`, `name: ClubSport Steering Wheel Formula V2`
- ClubSport Universal Hub V2: `rim_id: 21`, `name: ClubSport Universal Hub V2`
- CSL P1 V2: `rim_id: 8`, `name: CSL Steering Wheel P1 V2 / BMW`

### 2. Add a Wheel Image to `assets/`
Place a centered, front-facing PNG image of your steering wheel (recommended ~600×400 or 600×600) in `assets/`, e.g.:
```text
assets/wheel_mclaren_gt3_v2.png
```

### 3. Map the Rim in `fanatec_control/hardware.py`
Open `fanatec_control/hardware.py` and add a matching rule inside `match_rim_asset(rim_name, rim_id)`:
```python
    if "mclaren" in name_l or rim_id == "11":
        return "wheel_mclaren_gt3_v2.png"
```

### 4. (Optional) Add It to "My Garage" in `fanatec_control/app.py`
Open `fanatec_control/app.py`, locate `_build_garage_page()`, and add a tuple to the `wheels` list:
```python
    (
        "wheel_mclaren_gt3_v2.png",
        "CSL Elite McLaren GT3 V2",
        "300mm GT3 butterfly rim with dual-clutch paddles and OLED display.",
    ),
```

### 5. Test & Open a Pull Request
1. Launch `python3 main.py` and verify the wheel image appears and rotates smoothly on **Overview** and **Steering Wheel**.
2. Hot-swap to another wheel (or detach it) to confirm it switches cleanly.
3. Commit your changes and open a Pull Request!

## License
MIT
