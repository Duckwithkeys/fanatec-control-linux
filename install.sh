#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="${HOME}/.local/share/applications"
mkdir -p "${DESKTOP_DIR}"

chmod +x "${APP_DIR}/main.py"

cat > "${DESKTOP_DIR}/fanatec-control-linux.desktop" <<EOF
[Desktop Entry]
Name=Fanatec Control Linux
Comment=Native GTK4 Control Panel for Fanatec Wheelbases & Steering Wheels
Exec=python3 ${APP_DIR}/main.py
Icon=input-gaming
Terminal=false
Type=Application
Categories=Game;Settings;HardwareSettings;
Keywords=Fanatec;Wheel;SimRacing;ForceFeedback;BeamNG;
EOF

echo "Installed desktop launcher: ${DESKTOP_DIR}/fanatec-control-linux.desktop"
echo "To enable non-root tuning menu & LED permissions via terminal (or use the button in-app):"
echo "  sudo cp ${APP_DIR}/99-fanatec-tuning-perms.rules /etc/udev/rules.d/ && sudo udevadm control --reload-rules && sudo udevadm trigger"
