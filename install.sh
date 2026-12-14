#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
    echo "Error: Run ./install.sh as your regular user (not with sudo)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "Installing system HID <-> UPower bridge (sudo required)..."
sudo install -D -m 0755 "$SCRIPT_DIR/src/x12-kbd-backlight-bridge.py" /usr/local/libexec/x12-kbd-backlight-bridge.py
sudo install -D -m 0644 "$SCRIPT_DIR/systemd/x12-kbd-backlight-bridge.service" /etc/systemd/system/x12-kbd-backlight-bridge.service
sudo systemctl daemon-reload
sudo systemctl enable --now x12-kbd-backlight-bridge.service

echo "Installing user UPower <-> GNOME sync service..."
install -D -m 0755 "$SCRIPT_DIR/src/x12-kbd-backlight-gnome-sync.py" "$HOME/.local/libexec/x12-kbd-backlight-gnome-sync.py"
install -D -m 0644 "$SCRIPT_DIR/systemd/x12-kbd-backlight-gnome-sync.service" "$HOME/.config/systemd/user/x12-kbd-backlight-gnome-sync.service"
systemctl --user daemon-reload
systemctl --user enable --now x12-kbd-backlight-gnome-sync.service

echo "Disabling duplicate XF86KbdLightOnOff toggle in gsd-media-keys..."
gsettings set org.gnome.settings-daemon.plugins.media-keys keyboard-brightness-toggle "[]"
gsettings set org.gnome.settings-daemon.plugins.media-keys keyboard-brightness-toggle-static "[]"
systemctl --user kill -s KILL org.gnome.SettingsDaemon.MediaKeys.service || true

echo "Done! Both services are enabled and running."
