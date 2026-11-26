# Fanatec Control Linux

A native **GTK4 + Libadwaita** control panel for Fanatec Direct Drive wheelbases, steering wheels, and pedals on Linux (built on top of the `hid-fanatecff` kernel driver).

## Features
- **True 16-bit Linear Input Monitor:** Smooth steering angle gauge (rotating the attached wheel image live), linear Accelerator / Brake / Clutch meters, 2D Analog Joystick crosshair, FunkySwitch D-pad, and a live 108-button & rotary dial monitor.
- **Hot-Swap Wheel Detection:** Automatically detects when you swap steering wheels (e.g., ClubSport Formula V2, ClubSport Flat 2 V2, CSL P1 V2) and updates the active wheel display.
- **Full Fanatec Tuning Menu (`/sys/class/ftec_tuning`):** Live sliders for `SEN`, `FF`, `FFS` (Linear/Peak), `NDP`, `NFR`, `NIN`, `INT`, `FEI`, `FOR`, `SPR`, `DPR`, `FUL` (FullForce), `brF`, `BLI`, `SHO`, hardware slots `S_1–S_5`, `CENTER`, and `RESET`.
- **Safe Force Feedback & RGB LED Tester:** Torque-capped (max 25%) left/right nudge and sine rumble tests, plus RPM & Flag RGB LED sweep.
- **Game Profiles:** Save and apply named tuning presets (includes starters for BeamNG.drive, Formula/F1, GT3, and Drift/Rally).

## Requirements
- Linux with the [`hid-fanatecff`](https://github.com/gotzl/hid-fanatecff) kernel driver (pre-installed on Bazzite)
- Python 3 with PyGObject (GTK4 + Libadwaita) and `python-evdev`
- Wheelbase in **Red (PC Mode)** for full tuning-menu access

## Quick Start
```bash
./install.sh
python3 main.py
```

Click **Enable Permissions** in the top banner inside the app (or copy `99-fanatec-tuning-perms.rules` to `/etc/udev/rules.d/` and reload udev) to enable live tuning slider & LED writes without root.

## License
MIT
