#!/usr/bin/env python3
"""Sync UPower keyboard backlight state to GNOME Settings Daemon (gsd-power)."""

import logging
import signal
import sys
from typing import Optional

from gi.repository import Gio, GLib

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)
log = logging.getLogger("x12-kbd-backlight-gnome-sync")

UPOWER_BUS = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower/KbdBacklight"
UPOWER_IFACE = "org.freedesktop.UPower.KbdBacklight"

GSD_BUS = "org.gnome.SettingsDaemon.Power"
GSD_PATH = "/org/gnome/SettingsDaemon/Power"
GSD_KBD_IFACE = "org.gnome.SettingsDaemon.Power.Keyboard"
DBUS_PROPS_IFACE = "org.freedesktop.DBus.Properties"

LEVEL_TO_PCT = {0: 0, 1: 50, 2: 100}


class GnomeBacklightSync:
    def __init__(self) -> None:
        self.loop = GLib.MainLoop()
        self.sys_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.sess_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        self.sys_bus.signal_subscribe(
            UPOWER_BUS,
            UPOWER_IFACE,
            "BrightnessChanged",
            UPOWER_PATH,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_upower_brightness_changed,
        )

        self._sync_initial()

    def _get_upower_level(self) -> Optional[int]:
        try:
            res = self.sys_bus.call_sync(
                UPOWER_BUS,
                UPOWER_PATH,
                UPOWER_IFACE,
                "GetBrightness",
                None,
                GLib.VariantType("(i)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            return int(res.unpack()[0])
        except GLib.Error as exc:
            log.warning("UPower GetBrightness failed: %s", exc)
            return None

    def _get_gsd_pct(self) -> Optional[int]:
        try:
            res = self.sess_bus.call_sync(
                GSD_BUS,
                GSD_PATH,
                DBUS_PROPS_IFACE,
                "Get",
                GLib.Variant("(ss)", (GSD_KBD_IFACE, "Brightness")),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            return int(res.unpack()[0])
        except GLib.Error as exc:
            log.warning("gsd-power Get Brightness failed: %s", exc)
            return None

    def _set_gsd_pct(self, target_pct: int) -> None:
        try:
            self.sess_bus.call_sync(
                GSD_BUS,
                GSD_PATH,
                DBUS_PROPS_IFACE,
                "Set",
                GLib.Variant(
                    "(ssv)",
                    (GSD_KBD_IFACE, "Brightness", GLib.Variant("i", target_pct)),
                ),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            log.info("Synced gsd-power Keyboard.Brightness to %d%%", target_pct)
        except GLib.Error as exc:
            log.warning("gsd-power Set Brightness(%d) failed: %s", target_pct, exc)

    def sync_level_to_gsd(self, level: int) -> None:
        clamped = max(0, min(2, int(level)))
        target_pct = LEVEL_TO_PCT[clamped]
        current_pct = self._get_gsd_pct()
        if current_pct is not None and current_pct != target_pct:
            self._set_gsd_pct(target_pct)

    def _sync_initial(self) -> None:
        level = self._get_upower_level()
        if level is not None:
            self.sync_level_to_gsd(level)

    def _on_upower_brightness_changed(
        self,
        connection: Gio.DBusConnection,
        sender_name: str,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: GLib.Variant,
    ) -> None:
        level = int(parameters.unpack()[0])
        self.sync_level_to_gsd(level)

    def run(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._quit)
        self.loop.run()

    def _quit(self) -> bool:
        self.loop.quit()
        return False


def main() -> int:
    sync = GnomeBacklightSync()
    sync.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
