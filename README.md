# ThinkPad X12 Detachable Keyboard Backlight Bridge for GNOME

Bidirectional GNOME Quick Settings ↔ USB HID keyboard backlight bridge for the **Lenovo ThinkPad X12 Detachable Gen 1** (`20UW`) detachable folio keyboard (`17ef:60fe`, `Darfon Thinkpad X12 Detachable Gen 1 Folio case -1`).

## Why this exists

On the ThinkPad X12 Detachable Gen 1 under Linux:

1. `thinkpad_acpi` exposes `/sys/class/leds/tpacpi::kbd_backlight`, which is wired to the tablet's ACPI EC and **does not control the physical LEDs** on the detachable USB/pogo-pin folio keyboard (`17ef:60fe`).
2. As a result, clicking the **Keyboard** backlight toggle (`Off` / `Low` / `High`) in GNOME Quick Settings updates `tpacpi::kbd_backlight/brightness`, leaving the physical keyboard dark.
3. Meanwhile, `hid-lenovo` binds to `0003:17EF:60FE.0003` (`input1`), exposes `mute`, `micmute`, and `fn_lock`, and maps `Fn + Space` (`03 10 00 18`) to `KEY_KBDILLUMTOGGLE`, but does not yet expose the folio keyboard's own backlight LED via `/sys/class/leds/`.

See [UPSTREAM_BUG_REPORT.md](UPSTREAM_BUG_REPORT.md) for the full kernel bug report and [rfc-patches/](rfc-patches/) for the upstream Linux kernel RFC patch series targeting `drivers/hid/hid-lenovo.c` and `drivers/platform/x86/lenovo/thinkpad_acpi.c`.

## Upstream Kernel RFC Patches (`rfc-patches/`)

Generated against `torvalds/linux` master (`0c2bc7e77f8a46125d6da37a048612fe7dd4be24`):

- [0000-cover-letter.patch](rfc-patches/0000-cover-letter.patch) — Cover letter, testing notes, and maintainer/mailing-list recipients
- [0001-HID-lenovo-Add-keyboard-backlight-LED-support-for-Th.patch](rfc-patches/0001-HID-lenovo-Add-keyboard-backlight-LED-support-for-Th.patch) — Adds `::kbd_backlight` LED support (`0xC4` / Output Report `0x09`) and `LED_BRIGHT_HW_CHANGED` sync in `drivers/hid/hid-lenovo.c`
- [0002-platform-x86-thinkpad_acpi-Disable-non-functional-kb.patch](rfc-patches/0002-platform-x86-thinkpad_acpi-Disable-non-functional-kb.patch) — Disables the non-functional `tpacpi::kbd_backlight` ACPI stub on ThinkPad X12 Detachable Gen 1 in `drivers/platform/x86/lenovo/thinkpad_acpi.c`

Apply and compile-test against a Linux kernel tree:

```bash
git am /path/to/thinkpad-x12-kbd-backlight/rfc-patches/0001-*.patch /path/to/thinkpad-x12-kbd-backlight/rfc-patches/0002-*.patch
```

Or send upstream via `git send-email` (or attach the patches to a report at https://bugzilla.kernel.org):

```bash
git send-email \
  --to=jikos@kernel.org --to=bentiss@kernel.org \
  --to=hdegoede@redhat.com --to=ilpo.jarvinen@linux.intel.com \
  --cc=mpearson-lenovo@squebb.ca --cc=vishnuocv@gmail.com \
  --cc=linux-input@vger.kernel.org --cc=platform-driver-x86@vger.kernel.org \
  --cc=linux-kernel@vger.kernel.org \
  rfc-patches/*.patch
```

## Reverse-Engineered HID Protocol (`0003:17EF:60FE.0003`, `input1`)

- **Read current level:** `HIDIOCGFEATURE` on Report ID `0xC4` (Usage Page `0xFFA8`, Usage `0x18`, 1-byte Feature) returns `[0xC4, level]` where `level` is `0x00` (Off), `0x01` (Low), or `0x02` (High).
- **Write level:** Output Report `0x09` (Usage Page `0xFFA0`, 2-byte Output) with payload `[0x09, 0xC4, level]` (`0x00`, `0x01`, `0x02`) immediately sets the physical keyboard backlight and updates Feature Report `0xC4`.
- **Firmware echo quirk:** Every host write `09 c4 <level>` causes the keyboard firmware to emit Input Report `03 10 00 18` back to the host (the same raw report as pressing `Fn + Space`), which `hid-lenovo` translates to `KEY_KBDILLUMTOGGLE` (`XF86KbdLightOnOff`).

## How This Workaround Works

1. **`x12-kbd-backlight-bridge.service`** (`src/x12-kbd-backlight-bridge.py`, system service):
   - Dynamically locates `/dev/hidraw*` for `HID_ID=0003:000017EF:000060FE` (`.../input1`).
   - Listens to `org.freedesktop.UPower.KbdBacklight.BrightnessChanged` and writes `[0x09, 0xC4, level]` to the folio keyboard.
   - Ignores the `03 10 00 18` firmware echo right after host writes, while detecting real physical `Fn + Space` presses to read `0xC4` and update `UPower.KbdBacklight`.
   - Automatically reconnects across keyboard detach/reattach and system suspend/resume (`org.freedesktop.login1.Manager.PrepareForSleep`).
2. **`x12-kbd-backlight-gnome-sync.service`** (`src/x12-kbd-backlight-gnome-sync.py`, user service):
   - `gsd-power` ignores `"external"` UPower changes (`BrightnessChangedWithSource`). This lightweight session listener forwards `UPower.KbdBacklight.BrightnessChanged` to `org.gnome.SettingsDaemon.Power.Keyboard.Brightness` (`0` / `50` / `100`) so GNOME Quick Settings stays in sync when you press `Fn + Space`.
3. **Disable duplicate `XF86KbdLightOnOff` toggle in `gsd-media-keys`**:
   - Because the folio firmware already cycles `Off -> Low -> High -> Off` on `Fn + Space` (and emits `03 10 00 18` after host writes), clearing `keyboard-brightness-toggle` and `keyboard-brightness-toggle-static` prevents `gsd-media-keys` from firing a conflicting 2-state `Toggle()`.

## Prerequisites

- Linux with `hid-lenovo` and `upower` (`org.freedesktop.UPower.KbdBacklight`)
- GNOME 45+ (`gnome-settings-daemon` / `gsd-power` & `gsd-media-keys`)
- `python3` and `python3-gi` (PyGObject)

## Installation

Run as your normal user (not `sudo ./install.sh`; `sudo` will be invoked internally only for the system service):

```bash
git clone https://github.com/MatyEjsr/thinkpad-x12-kbd-backlight.git
cd thinkpad-x12-kbd-backlight
./install.sh
```

## Verification

Check both services are active:

```bash
systemctl status x12-kbd-backlight-bridge.service --no-pager
systemctl --user status x12-kbd-backlight-gnome-sync.service --no-pager
```

Test via GNOME's session D-Bus interface (`0`, `50`, `100`):

```bash
gdbus call --session --dest org.gnome.SettingsDaemon.Power \
  --object-path /org/gnome/SettingsDaemon/Power \
  --method org.freedesktop.DBus.Properties.Set \
  org.gnome.SettingsDaemon.Power.Keyboard Brightness "<100>"
```

Then test clicking **Keyboard** (`Off` / `Low` / `High`) in GNOME Quick Settings and pressing `Fn + Space` — both should physically change the backlight and stay in sync.

## Uninstall

```bash
./uninstall.sh
```

## License

[MIT](LICENSE)
