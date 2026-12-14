#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
    echo "Error: Run ./uninstall.sh as your regular user (not with sudo)." >&2
    exit 1
fi

echo "Removing user UPower <-> GNOME sync service..."
systemctl --user disable --now x12-kbd-backlight-gnome-sync.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/x12-kbd-backlight-gnome-sync.service"
rm -f "$HOME/.local/libexec/x12-kbd-backlight-gnome-sync.py"
systemctl --user daemon-reload

echo "Restoring default gsd-media-keys keyboard-brightness-toggle bindings..."
gsettings reset org.gnome.settings-daemon.plugins.media-keys keyboard-brightness-toggle
gsettings reset org.gnome.settings-daemon.plugins.media-keys keyboard-brightness-toggle-static
systemctl --user kill -s KILL org.gnome.SettingsDaemon.MediaKeys.service || true

echo "Removing system HID <-> UPower bridge (sudo required)..."
sudo systemctl disable --now x12-kbd-backlight-bridge.service 2>/dev/null || true
sudo rm -f /etc/systemd/system/x12-kbd-backlight-bridge.service
sudo rm -f /usr/local/libexec/x12-kbd-backlight-bridge.py
sudo systemctl daemon-reload

echo "Uninstalled cleanly."
