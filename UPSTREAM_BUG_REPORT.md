# Upstream Kernel Bug Report: ThinkPad X12 Detachable Gen 1 Folio (`17ef:60fe`) Keyboard Backlight Control

Target trackers:
- **Linux Kernel Bugzilla:** https://bugzilla.kernel.org/ (`Drivers` -> `Input Devices` / `Platform_x86`)
- **Mailing lists:** `linux-input@vger.kernel.org`, `platform-driver-x86@vger.kernel.org`

---

## Summary

On the **Lenovo ThinkPad X12 Detachable Gen 1** (`20UWS07K00`), GNOME / UPower keyboard backlight control fails physically because:

1. `thinkpad_acpi` exposes `/sys/class/leds/tpacpi::kbd_backlight` (`max_brightness = 2`), which writes to the tablet's ACPI EC (`MLCS` / `/proc/acpi/ibm/kbdlight`) and has **no effect** on the detachable USB HID folio keyboard (`17ef:60fe`).
2. `drivers/hid/hid-lenovo.c` binds to the folio keyboard (`USB_DEVICE_ID_LENOVO_X12_TAB`, `0x17ef:0x60fe`), registers `amber:mute`, `amber:micmute`, and `fn_lock`, and maps `Fn + Space` (`0x18001003`) to `KEY_KBDILLUMTOGGLE`, **but does not expose the folio keyboard's own backlight LED class device**.

## Environment

- **Hardware:** Lenovo ThinkPad X12 Detachable Gen 1 (`20UWS07K00`)
- **Firmware:** ThinkPad BIOS `R1GET65W (1.40 )`, EC `R1GHT40W`
- **Keyboard:** `17ef:60fe` (`Darfon Thinkpad X12 Detachable Gen 1 Folio case -1`)
- **Kernel:** `7.0.0-44-generic` (Ubuntu/Linux Mint 22.3)
- **Userspace:** `upower 1.90.3-1`, `gnome-settings-daemon 46.0`, `gnome-shell 46.0` (Wayland)

## HID Protocol Details (`0003:17EF:60FE.0003`, `usb-.../input1`)

Relevant vendor collections from `/sys/bus/hid/devices/0003:17EF:60FE.0003/report_descriptor`:

- **Report ID `0x09`** (Usage Page `0xFFA0`, Usage `0x01`): 2-byte Output (`0x91 0x82`), 2-byte Input (`0x81 0x82`) — same report used by `lenovo_led_set_tp10ubkbd()` (`TP10UBKBD_LED_OUTPUT_REPORT = 9`).
- **Report ID `0x54`** (Usage Page `0xFFA1`, Usage `0x11`): 1-byte Feature (`TP10UBKBD_FN_LOCK_LED`)
- **Report ID `0x74`** (Usage Page `0xFFA3`, Usage `0x13`): 1-byte Feature (`TP10UBKBD_MICMUTE_LED`)
- **Report ID `0x64`** (Usage Page `0xFFA2`, Usage `0x12`): 1-byte Feature (`TP10UBKBD_MUTE_LED`)
- **Report ID `0xB4`** (Usage Page `0xFFA6`, Usage `0x16`): 1-byte Feature (observed `b4 01`)
- **Report ID `0xC4`** (Usage Page `0xFFA8`, Usage `0x18`): 1-byte Feature — **Keyboard Backlight State**

### Verified Behavior

1. **Reading current brightness (`HIDIOCGFEATURE` on Report ID `0xC4`, 2 bytes):**
   - `c4 00` = Off (`0`)
   - `c4 01` = Low (`1`)
   - `c4 02` = High (`2`)
   - Attempting `HIDIOCSFEATURE` on `0xC4` times out (`ETIMEDOUT`).

2. **Setting brightness (Output Report `0x09` on `input1`):**
   - `[0x09, 0xC4, 0x00]` -> turns physical backlight **Off** (`0xC4` reads `c4 00`)
   - `[0x09, 0xC4, 0x01]` -> sets physical backlight to **Low** (`0xC4` reads `c4 01`)
   - `[0x09, 0xC4, 0x02]` -> sets physical backlight to **High** (`0xC4` reads `c4 02`)

3. **Firmware echo / `Fn + Space` interaction:**
   - Pressing `Fn + Space` toggles the backlight directly in the folio firmware (`0 -> 1 -> 2 -> 0`) and emits Input Report `03 10 00 18` (`TP_X12_RAW_HOTKEY_FN_SPACE`), updating Feature Report `0xC4`.
   - Writing `[0x09, 0xC4, <0|1|2>]` from the host **also causes the folio firmware to emit Input Report `03 10 00 18` immediately afterward**.
   - Because `hid-lenovo` currently translates every `03 10 00 18` into `KEY_KBDILLUMTOGGLE`, host writes trigger GNOME `gsd-media-keys` -> `gsd-power.Keyboard.Toggle()`, which fights the host-requested brightness level unless `KEY_KBDILLUMTOGGLE` is suppressed or replaced by `led_classdev_notify_brightness_hw_changed()`.

## Proposed Upstream Fix

1. **`drivers/hid/hid-lenovo.c`:**
   - For `USB_DEVICE_ID_LENOVO_X12_TAB` (`0x60fe`), register a `::kbd_backlight` LED class device (`max_brightness = 2`, `LED_BRIGHT_HW_CHANGED`) backed by Output Report `[0x09, 0xC4, brightness]` and initial read via `HIDIOCGFEATURE` (`0xC4`).
   - On receiving `TP_X12_RAW_HOTKEY_FN_SPACE` (`0x18001003`), read `0xC4` (ignoring echoes immediately following a host write) and call `led_classdev_notify_brightness_hw_changed()` instead of emitting a duplicate `KEY_KBDILLUMTOGGLE` event (since the firmware already performs the toggle in hardware).
2. **`drivers/platform/x86/lenovo/thinkpad_acpi.c`:**
   - Avoid registering the non-functional `tpacpi::kbd_backlight` LED on `ThinkPad X12 Detachable Gen 1` (or where the folio keyboard handles backlight over USB HID), so `upowerd` automatically binds `/org/freedesktop/UPower/KbdBacklight` to the `hid-lenovo` LED device.

## Userspace Workaround

A working userspace bridge (`hidraw` <-> `UPower` <-> `gsd-power`) demonstrating and verifying this protocol is available at:
https://github.com/MatyEjsr/thinkpad-x12-kbd-backlight
