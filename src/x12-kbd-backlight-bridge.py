#!/usr/bin/env python3
"""Bridge UPower keyboard backlight D-Bus interface to ThinkPad X12 folio HID."""

import fcntl
import glob
import logging
import os
import signal
import sys
import time
from typing import Optional

from gi.repository import Gio, GLib

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
)
log = logging.getLogger("x12-kbd-backlight-bridge")

HID_ID_TARGET = "0003:000017EF:000060FE"
HID_PHYS_SUFFIX = "/input1"
REPORT_ID_OUTPUT = 0x09
REPORT_ID_BACKLIGHT = 0xC4
FN_SPACE_PREFIX = b"\x03\x10\x00\x18"

UPOWER_BUS = "org.freedesktop.UPower"
UPOWER_PATH = "/org/freedesktop/UPower/KbdBacklight"
UPOWER_IFACE = "org.freedesktop.UPower.KbdBacklight"

LOGIN1_BUS = "org.freedesktop.login1"
LOGIN1_PATH = "/org/freedesktop/login1"
LOGIN1_IFACE = "org.freedesktop.login1.Manager"

# Linux ioctl macro for HIDIOCGFEATURE
_IOC_NRBITS = 8
_IOC_TYPEBITS = 8
_IOC_SIZEBITS = 14
_IOC_NRSHIFT = 0
_IOC_TYPESHIFT = _IOC_NRSHIFT + _IOC_NRBITS
_IOC_SIZESHIFT = _IOC_TYPESHIFT + _IOC_TYPEBITS
_IOC_DIRSHIFT = _IOC_SIZESHIFT + _IOC_SIZEBITS
_IOC_WRITE = 1
_IOC_READ = 2


def hidiocgfeature(length: int) -> int:
    return (
        ((_IOC_READ | _IOC_WRITE) << _IOC_DIRSHIFT)
        | (ord("H") << _IOC_TYPESHIFT)
        | (0x07 << _IOC_NRSHIFT)
        | (length << _IOC_SIZESHIFT)
    )


def find_x12_input1_hidraw() -> Optional[str]:
    """Locate the /dev/hidraw* node for the X12 folio vendor/control interface."""
    for uevent_path in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        data: dict[str, str] = {}
        try:
            with open(uevent_path, "r", encoding="utf-8") as f:
                for line in f:
                    if "=" in line:
                        k, v = line.strip().split("=", 1)
                        data[k] = v
        except OSError:
            continue
        if (
            data.get("HID_ID") == HID_ID_TARGET
            and data.get("HID_PHYS", "").endswith(HID_PHYS_SUFFIX)
        ):
            return "/dev/" + uevent_path.split("/")[4]
    return None


def read_hw_level(fd: int) -> Optional[int]:
    """Read current keyboard backlight level (0, 1, 2) from feature report 0xC4."""
    buf = bytearray([REPORT_ID_BACKLIGHT, 0])
    fcntl.ioctl(fd, hidiocgfeature(2), buf)
    val = buf[1]
    return val if val in (0, 1, 2) else None


def write_hw_level(fd: int, level: int) -> None:
    """Write keyboard backlight level (0, 1, 2) via Output Report 0x09."""
    clamped = max(0, min(2, int(level)))
    os.write(fd, bytes([REPORT_ID_OUTPUT, REPORT_ID_BACKLIGHT, clamped]))


class X12BacklightBridge:
    def __init__(self) -> None:
        self.loop = GLib.MainLoop()
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.fd: Optional[int] = None
        self.dev_path: Optional[str] = None
        self.io_watch_id: Optional[int] = None
        self.reconnect_timer_id: Optional[int] = None
        self.sync_timer_id: Optional[int] = None
        self.ignore_hid_echo_until: float = 0.0
        self.pending_upower_echo: Optional[tuple[int, float]] = None

        self.bus.signal_subscribe(
            UPOWER_BUS,
            UPOWER_IFACE,
            "BrightnessChanged",
            UPOWER_PATH,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_upower_brightness_changed,
        )
        self.bus.signal_subscribe(
            LOGIN1_BUS,
            LOGIN1_IFACE,
            "PrepareForSleep",
            LOGIN1_PATH,
            None,
            Gio.DBusSignalFlags.NONE,
            self._on_prepare_for_sleep,
        )

        if not self._open_hidraw(sync_to_upower=True):
            self._schedule_reconnect()

    def _close_hidraw(self) -> None:
        if self.io_watch_id is not None:
            GLib.source_remove(self.io_watch_id)
            self.io_watch_id = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
            self.dev_path = None

    def _schedule_reconnect(self) -> None:
        if self.reconnect_timer_id is None:
            self.reconnect_timer_id = GLib.timeout_add_seconds(
                2, self._on_reconnect_timer
            )

    def _on_reconnect_timer(self) -> bool:
        if self._open_hidraw(sync_to_upower=True):
            self.reconnect_timer_id = None
            return False
        return True

    def _open_hidraw(self, sync_to_upower: bool) -> bool:
        dev = find_x12_input1_hidraw()
        if not dev:
            return False
        if self.fd is not None and self.dev_path == dev:
            return True

        self._close_hidraw()
        try:
            fd = os.open(dev, os.O_RDWR | os.O_NONBLOCK)
        except OSError as exc:
            log.warning("Failed to open %s: %s", dev, exc)
            return False

        self.fd = fd
        self.dev_path = dev
        self.io_watch_id = GLib.io_add_watch(
            fd,
            GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
            self._on_hidraw_event,
        )
        log.info("Connected to X12 folio %s", dev)

        if sync_to_upower:
            self._sync_hw_to_upower()
        return True

    def _get_upower_level(self) -> Optional[int]:
        try:
            res = self.bus.call_sync(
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

    def _set_upower_level(self, level: int) -> None:
        self.pending_upower_echo = (level, time.monotonic() + 0.5)
        try:
            self.bus.call_sync(
                UPOWER_BUS,
                UPOWER_PATH,
                UPOWER_IFACE,
                "SetBrightness",
                GLib.Variant("(i)", (level,)),
                None,
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            log.info("Synced UPower brightness to %d", level)
        except GLib.Error as exc:
            self.pending_upower_echo = None
            log.warning("UPower SetBrightness(%d) failed: %s", level, exc)

    def _sync_hw_to_upower(self) -> bool:
        self.sync_timer_id = None
        if self.fd is None:
            return False
        try:
            hw_level = read_hw_level(self.fd)
        except OSError as exc:
            log.warning("Failed to read 0xC4: %s", exc)
            self._close_hidraw()
            self._schedule_reconnect()
            return False

        if hw_level is None:
            return False

        up_level = self._get_upower_level()
        if up_level != hw_level:
            self._set_upower_level(hw_level)
        return False

    def _on_upower_brightness_changed(
        self,
        connection: Gio.DBusConnection,
        sender_name: str,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: GLib.Variant,
    ) -> None:
        level = max(0, min(2, int(parameters.unpack()[0])))
        now = time.monotonic()
        if self.pending_upower_echo is not None:
            echo_level, deadline = self.pending_upower_echo
            if now < deadline and echo_level == level:
                self.pending_upower_echo = None
                log.debug("Ignoring self-synced UPower BrightnessChanged(%d)", level)
                return
            if now >= deadline:
                self.pending_upower_echo = None

        if self.fd is None and not self._open_hidraw(sync_to_upower=False):
            self._schedule_reconnect()
            return

        assert self.fd is not None
        try:
            current = read_hw_level(self.fd)
            if current != level:
                self.ignore_hid_echo_until = time.monotonic() + 0.35
                write_hw_level(self.fd, level)
                log.info("Applied UPower brightness %d -> HID 09 c4 %02x", level, level)
        except OSError as exc:
            log.warning("Failed to write HID brightness %d: %s", level, exc)
            self._close_hidraw()
            self._schedule_reconnect()

    def _on_hidraw_event(self, fd: int, condition: GLib.IOCondition) -> bool:
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            log.info("X12 folio disconnected (%s)", self.dev_path)
            self._close_hidraw()
            self._schedule_reconnect()
            return False

        if condition & GLib.IO_IN:
            saw_fn_space = False
            while True:
                try:
                    pkt = os.read(fd, 128)
                except BlockingIOError:
                    break
                except OSError as exc:
                    log.info("HID read error (%s), disconnecting: %s", self.dev_path, exc)
                    self._close_hidraw()
                    self._schedule_reconnect()
                    return False

                if not pkt:
                    break
                if len(pkt) >= 4 and pkt[:4] == FN_SPACE_PREFIX:
                    saw_fn_space = True

            if saw_fn_space:
                if time.monotonic() < self.ignore_hid_echo_until:
                    log.debug("Ignoring firmware 03 10 00 18 echo from host write")
                else:
                    if self.sync_timer_id is not None:
                        GLib.source_remove(self.sync_timer_id)
                    self.sync_timer_id = GLib.timeout_add(80, self._sync_hw_to_upower)

        return True

    def _on_prepare_for_sleep(
        self,
        connection: Gio.DBusConnection,
        sender_name: str,
        object_path: str,
        interface_name: str,
        signal_name: str,
        parameters: GLib.Variant,
    ) -> None:
        sleeping = bool(parameters.unpack()[0])
        if not sleeping:
            GLib.timeout_add_seconds(1, self._on_resume_sync)

    def _on_resume_sync(self) -> bool:
        self._close_hidraw()
        if not self._open_hidraw(sync_to_upower=True):
            self._schedule_reconnect()
        return False

    def run(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._quit)
        self.loop.run()

    def _quit(self) -> bool:
        self._close_hidraw()
        self.loop.quit()
        return False


def main() -> int:
    bridge = X12BacklightBridge()
    bridge.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
