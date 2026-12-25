# MSI Control

English | [简体中文](README_zh.md)

An **MSI Center-style** control application for **Ubuntu 24.04**, designed for systems
such as the **MSI MEG Z890 Vision X AI 2nd (MS-B921)** with Mystic Light lighting
control and a front-panel touch display.

The UI is inspired by Windows MSI Center 2.0: top navigation for
Performance Overview / Features / Settings, a Mystic Light effect grid, Cooling Wizard
fan cards, and an AI HMI display preview. It adds **motherboard fan monitoring and
curve editing**; whether fan writes work depends on the kernel driver (see below).

```
┌────────────────────────────────────────────────────────────────────┐
│  MSI Center                                               —  □  ×  │
├────────────────────────────────────────────────────────────────────┤
│        Overview           Features          Settings   ▦   ⚙   ●  │
│  ───────────────                                                   │
├────────────────────────────────────────────────────────────────────┤
│  Features                                                          │
│  ┌────────────────┐ ┌────────────────┐ ┌────────────────┐         │
│  │  Mystic Light  │ │ Cooling Wizard │ │ AI HMI Display │         │
│  │  Mystic Light  │ │ Cooling Wizard │ │ Vision X       │         │
│  │  Open →        │ │ Open →         │ │ Open →         │         │
│  └────────────────┘ └────────────────┘ └────────────────┘         │
│                                                                    │
│  Mystic Light: effect grid + color / brightness / speed + zones    │
│  Cooling Wizard: CPU / pump / system fans + draggable curves +     │
│                  Silent / Balanced / Performance presets           │
│  Overview: CPU/GPU rings, temps, GPU info, memory, disk, fans      │
└────────────────────────────────────────────────────────────────────┘
```

## Features

**Lighting (Mystic Light)**

- **Built-in direct MSI backend**: drives `1462:921b` via `hidraw` (Nuvoton MCU,
  761-byte protocol), independent of whether OpenRGB supports the device; only sends
  HID feature reports and never touches SMBus.
- Also connects devices recognized by OpenRGB (keyboards/memory, etc.), switchable
  through the "Controlled Device" card.
- Software effects: Off, Static, Breathing, Rainbow, Wave, Dual-color Gradient,
  **CPU temperature sync**.
- Zone colors, brightness, speed, device firmware built-in modes, and save to device.
- 3 lighting profiles (1/2/3) that automatically save/restore current parameters when
  switched.
- Master lighting switch, live LED preview, automatic reconnect after device
  disconnection; use `--simulate` without hardware.

**Fans (MSI Center "Cooling Wizard")**

- Reads **CPU fan / pump / system fan** speeds and temperatures through Linux
  `hwmon`; supports common Super I/O chips such as `nct6775`, `nct6683`, and IT87.
- **Driver status first**: this generation of MSI Z890 uses the **NCT6687D-R**, and
  the default `nct6683` driver on Ubuntu 24.04 provides read-only monitoring and
  **cannot write PWM**; see [Fan Control Notes](#fan-control-notes). The UI
  automatically falls back to read-only mode and shows the reason.
- On kernels whose drivers support PWM writes, two modes are available:
  - **MSI Center Mode**: the app takes over PWM and adjusts speed in real time
    according to custom curves;
  - **BIOS Mode**: restores motherboard firmware automatic control (default, safest).
- Each fan can independently select a temperature source (CPU package, CPU socket,
  PECI, system temperature, MOS, PCH, ...) and enable/disable its curve; pumps use a
  more conservative high-speed curve by default.
- Preset curves: Silent / Balanced / Performance / Full Speed; the curve graph
  supports dragging nodes, double-clicking to add, and right-clicking to delete.
- 5 fan profiles to save different curves for different scenarios.
- Restores BIOS auto mode on exit; write failures pause control and show permission
  troubleshooting instructions.
- **Does not take over fans by default**; you must manually click "MSI Center Mode"
  the first time.
- When the driver is read-only, RPM/PWM are still visible; `--simulate` fully
  previews the curve editing UI.

**Secondary Display (AI HMI / Vision X Display)**

- Portrait full-screen dashboard: time/date, large CPU temperature ring,
  CPU/memory/GPU/network/fan tiles.
- Second page with trend charts: CPU temperature, GPU load, network download
  (3-minute history).
- Touch interaction: swipe left/right to switch pages, tap bottom dots to switch
  pages, Esc to exit.
- Settings page with **9:16 live preview**, display selection, refresh interval,
  and accent color.
- **Monitor brightness**: DDC/CI (MCCS VCP 0x10) dimming; the front-panel MSI Vision
  small display usually does not support it.
- **Front-panel backlight**: MS-B921-specific NCT6687D driver extension supporting
  brightness, sleep, and wake. See [Installation and Verification](#ms-b921-front-panel-backlight).
- **Front-panel video output**: turn GNOME video output off and back on independently.

**Interface**

- MSI Center 2.0-inspired: pure black title bar, top gradient underline navigation,
  dark cards, and brand red `#eb2c43`.
- Interface language switching between Simplified Chinese and English in Settings,
  applied immediately and persisted in `config.json`.
- Performance Overview: large rings + metric cards + hardware information + fan
  speed list.
- All network/sysfs/DDC operations run on background threads; the UI only reads
  immutable state snapshots and never freezes.

## Quick Start

```bash
cd ~/code/msi_vision_x_control
./install.sh                # Do not use sudo: the script requests elevation as needed

msi-control                 # Open the MSI Center-style console
msi-control --simulate      # Preview lighting/fan UI without hardware (5 virtual fans)
msi-control --page fan      # Open Cooling Wizard directly
msi-control --kiosk         # Show only the full-screen secondary display dashboard (autostart)
msi-control --tray          # Keep only a status bar icon; click it to open the window (autostart mode)
```

`install.sh` does the following:

1. Installs `python3-psutil` if missing;
2. Installs OpenRGB (optional; failure does not affect direct case-lighting control);
3. Installs udev rules for `1462:921b`;
4. Tries to load the `nct6775` / `nct6683` modules, creates the `msi-fan` group, and
   installs the fan permission script and udev rules (permissions only fix file
   permissions and do not make a read-only PWM driver writable);
5. Generates the `msi-control` command and desktop entry;
6. Configures autostart: logs in with `--tray`, stays in the status bar, and opens
   the main window when you click the status bar icon (`--no-autostart` skips it;
   `--autostart` instead opens the full-screen secondary display dashboard at login,
   while the status bar icon can still open the main window).

When the tray icon is available, left-click the status bar icon to open the main
window, and closing the main window hides it to the status bar instead of quitting.
Right-click the status bar icon and choose "Quit MSI Control" to exit.

Fan permissions require a re-login (for the `msi-fan` group to take effect), or
re-running `./install.sh`: the installer uses `setfacl` to grant the current user
temporary access.

**Ubuntu 24.04 default-kernel fan limitation**: the NCT6687D-R usually only reports
fan speed; `pwmN` is read-only and has no `pwmN_enable`, so "MSI Center Mode" is
disabled. This is not a permission issue, and installing udev rules cannot fix it.
See the driver notes below.

Other options:

| Option | Description |
| --- | --- |
| `--simulate` | Use built-in virtual lighting devices (MSI motherboard + memory) |
| `--kiosk` | Start only the full-screen secondary display dashboard |
| `--tray` | Start in the status bar without opening the main window (default autostart mode) |
| `--dashboard` | Start the main window and immediately open the secondary display |
| `--windowed` | Show the dashboard in a window (debugging, not full-screen) |
| `--page PAGE` | Startup page: `overview` / `hub` / `lighting` / `fan` / `display` / `settings` |
| `--screenshot PATH` | Render the UI to PNG and exit (self-check) |
| `--debug` | Enable debug logging |

## Interface Guide

### Performance Overview

Corresponds to MSI Center's "Performance Overview": on the left, a large CPU
temperature ring, CPU frequency, and CPU/GPU load rings; on the right, GPU usage,
CPU core/socket temperatures, graphics card information, memory, system disk, and a
fan speed list.

### Features

Corresponds to MSI Center's "Features" page: three feature cards for Mystic Light,
Cooling Wizard, and AI HMI Display. Click a card to open its settings; the top
"Features" tab always returns here.

### Mystic Light

Inspired by MSI Center's lighting effect grid:

- Top: master lighting switch and 3 lighting profiles;
- Device cards: motherboard/memory and other lighting devices, click to switch;
- Effect cards: Off, Static, Breathing, Rainbow, Wave, Dual-color Gradient, CPU
  Temperature;
- Right side: primary/secondary colors, 8 preset colors, brightness, speed, and
  device built-in modes;
- Bottom: "Apply / Cancel"; zone colors are sent immediately when clicked.

### Cooling Wizard

Inspired by MSI Center's "Cooling Wizard":

- 5 profile tabs;
- "MSI Center Mode / BIOS Mode" switch;
- CPU fan, pump, and system fan cards showing live RPM and duty cycle;
- Temperature source, curve enable switch, and draggable curve for the selected
  fan;
- Silent / Balanced / Performance / Full Speed presets;
- Graphics card fan tools area (monitor-only on Linux; see "Known Limitations").

### AI HMI Display

Run `python3 -m msi_control --page display`, select the front display under
"Target Display", then click "Open Dashboard".
Auto mode prefers MSI Vision, then a unique portrait display. When there is only one
landscape display, select it manually; if the specified output is offline, it will
not fall back to another display.
For a single-screen trial, run
`python3 -m msi_control --simulate --page display --dashboard --windowed`.

- When closed, the left side shows an overview sample; when open, it mirrors the
  actual dashboard.
- Click "Performance Overview", "Live Trends", or "Clock" to switch immediately and
  save that page for the next launch.
- The carousel interval is 5 to 600 seconds. Swiping, tapping the bottom dots, or
  using the left/right arrow keys switches pages temporarily and resets the timer.
  Press Esc to exit the dashboard.
- You can configure auto-open at startup, refresh interval, and accent color, and
  control DDC/CI-capable monitor brightness and the front display power switch.

### Settings

Contains lighting connection, fan safety, permissions, language, and about. The
**Interface Language** dropdown switches between 简体中文 and English and applies
immediately; the selection is stored in `language` in `config.json`.

## Fan Control Notes

### Bottom Line: Ubuntu 24.04 Default Kernel Can Read but Cannot Write

This **MEG Z890 Vision X AI 2nd (MS-B921)**, like other MSI Z890 boards of the same
generation, uses the **Nuvoton NCT6687D-R** (MSI-customized EC, customer ID
`0x029E` observed on this unit). The `nct6683` driver in the Ubuntu 24.04 default kernel has two limitations
for it:

> Always rely on the actual output of `grep . /sys/class/hwmon/hwmon*/name` on Ubuntu.
> If it shows `nct6799` / `nct6798` or similar, the board uses the `nct6775` path,
> which is usually writable and not subject to the NCT6687D limitation below.

1. **The 6.8 kernel may not detect it automatically**: 6.8 only registers MSI
   `0x200` / `0x201`, not `0x20d` / `0x207`; `force=1` is required to load it for
   read-only monitoring. 6.14+ HWE kernels have added both IDs and usually expose
   fans automatically;
2. **PWM is read-only**: even when the driver binds, `pwmN` on MSI boards is `0444`
   and there is no `pwmN_enable`; writing PWM returns `EACCES/EPERM`.

Fan write support for MSI NCT6687D-R is a patch series submitted to Linux hwmon
after October 2026 (`pwmN_enable` + manual mode + fan curve reading), and it **has
not entered Ubuntu 24.04's 6.8 / 6.14 HWE kernels**. Therefore:

| Feature | Ubuntu 24.04 default kernel | Notes |
| --- | --- | --- |
| Fan speed / temperature | ⚠️ 6.8 needs `force=1`; 6.14+ HWE automatic | Read-only monitoring |
| Motherboard PWM curve writes | ❌ Not supported | Requires a newer kernel with MSI patches |
| Lighting (HID / OpenRGB) | ✅ | Unaffected by this limitation |
| Secondary display (DRM / DDC) | ✅ | Unaffected by this limitation |

The app detects this automatically: Cooling Wizard shows **"Read-Only Monitoring"**,
disables "MSI Center Mode", and explains the reason in a banner. `--simulate` still
provides a full preview of the curve editing UI.

### Checking on Ubuntu

Run the read-only check script first:

```bash
./tools/check_drivers.sh
```

Or check manually:

```bash
uname -r
sudo modprobe nct6683
sudo modprobe nct6683 force=1     # try this if the previous step did not create a hwmon device
dmesg | grep -i nct6683
grep . /sys/class/hwmon/hwmon*/name
ls -l /sys/class/hwmon/hwmon*/pwm*
```

Typical read-only output (indicates writes are unavailable):

```
-r--r--r--  ... pwm1
-r--r--r--  ... pwm11
# no pwm1_enable / pwm11_enable
```

On NCT6687 the app requires both `pwmN` and `pwmN_enable` to be writable and
the current mode to be 1 or 2 for each channel.

### Experimental MS-B921 Fan and Backlight Driver

On Ubuntu 24.04 HWE `7.0.0`, `--fans` downloads a pinned, checksum-verified
upstream `nct6683` with manual fan control and automatic mode restoration.
It retains the display extension. Support for this board's `0x029E` firmware
remains experimental. Do not use `force=1` for this.
Select BIOS mode and exit any fan control apps before installing.

```bash
python3 tools/build_vision.py --fans
bash tools/install_vision.sh --sign-mok --prepared
```

These commands assume an enrolled Ubuntu MOK. For other signing options see
[backlight installation](#ms-b921-front-panel-backlight). Reboot, then check
the interface as a regular user without writing to hardware:

```bash
python3 tools/fan_probe.py
python3 -m msi_control.panel status
cat /sys/module/nct6683/parameters/vision_fan_mask
```

By default, only CPU and chassis channels on the matching board, chip and port are
considered. The seven-point automatic curves must have nondecreasing temperatures
and outputs. Mode `0x40` uses 8-bit duty. This unit's `0xc0` data is interpreted as
16-bit RPM targets, restricted to 256 through 10000 with the engine locked,
checked and idle. RPM targets are not exposed as PWM points. Manual mode uses a
separate duty command. The firmware curves and pump (`pwm2`) stay read-only.

`candidates` lists possible channels and `enabled` those accepted, not currently
under manual control. The captured sample gives `0xe001` (1, 14, 15, 16). Stay
in BIOS mode if the mask is zero. `probe` records the decision at driver load;
`mode`, `points` and `now` are a fresh read-only sample. Failure codes include
`mode` (unknown format), `wide` (duty above 255), `rpm-range` (speed out of
range), `engine` (not ready) and `invalid` (temperature or monotonicity error).

**Hardware result:** Raising chassis fan 14 from 21% to 36% duty increased its
speed from 627 to 972 RPM in three seconds. The test confirmed a return to BIOS
automatic mode. The user also confirmed speed control on CPU fan 1 and chassis
fans 15 and 16.

MSI Center Mode controls all writable channels
with enabled curves. To control only fan 14, select BIOS Mode, disable the curves
for channels 1, 15 and 16, then enable MSI Center Mode.

Optional retest: select BIOS Mode, close the console and other fan controllers,
and leave the system idle. Only if the selected fan is spinning, automatic and
writable with `probe=ok` and `now=ok`, run `python3 tools/fan_probe.py --test 14`.
Substitute `15` or `16` to test the other channels. Confirm automatic mode has
been restored before testing the next fan. This raises
one selected fan (14, 15 or 16) by 15 percentage points for three seconds, checks
duty and RPM, then attempts to restore and verify automatic mode. Do not enable
global control if readings are unexpected. Reboot if recovery is not confirmed.

To revert to backlight only, run `bash tools/install_vision.sh --sign-mok --fetch`
and reboot.

#### Optional full-speed pump control (experimental)

**Hardware result:** `--test-pump` switched pump 2 from BIOS auto to manual full
speed for three seconds and confirmed the return to auto. The pump reported
3183 RPM before takeover and 3174 RPM in manual mode, both at 255/255 duty.
The seven `5000` values are firmware curve data, not measured RPM. The minimum supported
duty is unknown. Only BIOS automatic mode and manual 100% are supported. There
is no pump speed reduction, stop command or pump curve. The default `--fans`
build leaves this option off. Select BIOS mode and exit fan controllers first.

```bash
python3 tools/build_vision.py --fans --pump
bash tools/install_vision.sh --sign-mok --prepared
```

Reboot and run `python3 tools/fan_probe.py` without arguments. `vision_pump=Y`
only enables probing. Expect `0xe003` if the other four channels also pass.
Only when channel 2 is automatic, mode-switchable, at 255/255, with `fan2 probe=ok`
and `now=ok`, run the following on an idle system:

```bash
python3 tools/fan_probe.py --test-pump
```

This writes `pwm2_enable`, holds full speed for three seconds, checks mode,
duty and RPM, then attempts to restore and verify BIOS auto mode. No RPM rise is
expected. The 2500 to 4000 RPM check is specific to this installation, not a
manufacturer rating. Stop on `pump-rpm`, `pump-duty` or other probe errors.
Check the pump and reboot if recovery cannot be confirmed.

Cooling Wizard's full-speed pump switch is separate from fan presets and is
not saved across restarts. Turning it off, normal shutdown or a bad reading
triggers an attempt to restore BIOS control. `pwm2` remains read-only, including
for `--set 2`. To revert to four fans and backlight, run
`bash tools/install_vision.sh --sign-mok --fans` and reboot.

### Options

1. **Recommended: keep using BIOS fan curves** (the app's read-only page still shows
   speed/temperature).
2. **Read-only monitoring**: `sudo modprobe nct6683 force=1`. To load it automatically
   after reboot, create `/etc/modprobe.d/msi-control-fan.conf`:
   ```
   options nct6683 force=1
   ```
   This does not make PWM writable; it only fixes the "no fans visible" problem.
   `force=1` is an unverified combination, and some sensor readings may be inaccurate,
   so it is only recommended for observation.
3. **Use a patched kernel** (only if you are willing to accept kernel/driver risk):
   - `hwmon: (nct6683) Add fan control support for MSI boards with NCT6687D-R`
     (Hamza Mahfooz, 2026-10)
   - `hwmon: (nct6683) Report the fan curves of MSI boards with NCT6687D-R`
     (Tomasz Bojanowski, 2026-11)
   - Verify that the driver supports this board's EC customer ID. Pay attention to Secure
     Boot module signing, NVIDIA drivers, and compatibility with Ubuntu 24.04
     userspace; replacing the kernel with an arbitrary 7.x kernel is not recommended.

### How It Works (When the Driver Supports PWM Writes)

On Windows, MSI Center accesses the motherboard EC through the MSI service. On
Linux, the equivalent is:

```
/sys/class/hwmon/hwmonX/name          nct6799 / nct6687 / it8688 ...
/sys/class/hwmon/hwmonX/fanN_input    Fan speed (RPM)
/sys/class/hwmon/hwmonX/tempN_input   Temperature (millidegrees Celsius)
/sys/class/hwmon/hwmonX/pwmN          Duty cycle (0–255)
/sys/class/hwmon/hwmonX/pwmN_enable   1=manual 2=firmware auto (NCT6687D-R)
```

The app automatically detects hwmon devices that have pwm/fan channels and whose
names match `nct67*` / `nct668*` / `it8*`, excluding GPU/CPU/NVMe hwmon devices to
avoid accidental writes.

"MSI Center Mode" does the following:

1. Records the current `pwmN_enable`;
2. Writes `pwmN_enable=1`;
3. Calculates duty cycle from the curve and writes `pwmN`;
4. Restores the original automatic mode on exit or when switching back to BIOS Mode.

### Default Policy

- **Does not take over** fans on first launch; shows read-only data;
- Minimum duty cycle defaults to 18% to prevent fans from stopping at low load
  (adjustable on the Settings page);
- Curve hysteresis defaults to 2% to avoid frequent sysfs writes near thresholds;
- Pumps (name contains `PUMP` / `水泵`) default to a conservative 55%→100% curve;
- All write operations run serially on a background thread; failures pause control
  and show a permission hint.

### Permissions

`pwmN` must be writable. `install.sh` creates the `msi-fan` group and installs the
permission script, but it can only change **file permissions**; if the kernel fixes
`pwmN` at `0444`, the permission script cannot make it writable. The UI distinguishes
the two cases:

- `pwmN_enable` exists and the node is writable → permission issue; install the rules
  as prompted;
- No `pwmN_enable` and the node is read-only → driver limitation; a patched kernel is
  required.

Use the CLI to check channels and the reason for read-only access (no GTK required):

```bash
python3 tools/fan_probe.py
python3 tools/fan_probe.py --set 1 60    # only effective when the driver supports writes
python3 tools/fan_probe.py --auto 1
```

## Lighting Effects

| Effect | Description | Dependency |
| --- | --- | --- |
| Static | Primary color fills all LEDs | Direct mode |
| Breathing | Brightness pulse blending primary/secondary colors | Direct mode |
| Rainbow | Hue scrolls along the LEDs + time | Direct mode |
| Wave | Hue moves backward along the LEDs | Direct mode |
| Dual-color Gradient | Primary ↔ secondary back-and-forth gradient | Direct mode |
| CPU Temperature | Cool → warm colors follow CPU temperature, pulsing at high temps | Direct mode + coretemp |
| Off | All black | Direct mode |

These effects are computed by the app at about 20 FPS and sent LED by LED; after the
app closes, the device returns to the last color sent. To keep an effect after
closing the app, use "Device Built-in Mode" and click "Save to Device".

## Secondary Display Notes

- The app prefers MSI Vision, then a portrait secondary display; you can also select
  one manually on the "AI HMI Display" page.
- Monitor brightness is set via DP/HDMI DDC/CI (`VCP 0x10`); the front-panel MSI
  Vision small display usually does not respond to DDC/CI.
- Front-panel video output uses GNOME Mutter DisplayConfig to identify MSI Vision and
  turn its output off/on; GNOME/Wayland only. When turned off, the picture disappears,
  but the panel backlight stays on.
- Touch operations: swipe left/right to switch pages, tap bottom dots to switch
  pages, Esc to exit.

### MS-B921 Front-Panel Backlight

On this machine, "Sleep" sets the backlight to 0 while keeping touch and video output
active. Wake restores the previous backlight value. "Close Dashboard" only closes the
app window. "Front-Panel Video Output" changes the display layout via GNOME and is
controlled separately from the backlight.

**Verification scope** — Verified against local Windows software, registry, and logs.
The module was compiled on Ubuntu 24.04 with 6.8.0-31-generic kernel headers and
tested via simulated ports and GTK. WSL cannot see the motherboard EC; brightness
and touch still require testing on native Linux.

#### Native Ubuntu Installation

The extension is built together with the [Linux nct6683 driver](https://github.com/torvalds/linux/blob/v6.8/drivers/hwmon/nct6683.c),
reusing EC Port 1 and the sensor mutex requested by the driver. The regular
`install.sh` does not install the kernel extension. Check `uname -r` and run the
appropriate commands as a regular user from the repository root.

**Ubuntu 24.04 HWE, 7.0.0**: If no matching source package is available and you
use the stock driver, `--fetch` retrieves only the upstream Linux v7.0 `nct6683.c`
and checks its SHA-256 before building. Tested for compilation on `7.0.0-44-generic`.
The signing step requires an already enrolled Ubuntu Machine Owner Key (MOK).

```bash
sudo apt install build-essential "linux-headers-$(uname -r)" mokutil
python3 tools/build_vision.py --fetch
bash tools/install_vision.sh --sign-mok --prepared
```

`--sign-mok` uses the kernel's `sign-file` with the local Ubuntu MOK. It does
not enroll keys or change Secure Boot settings. Omit `--sign-mok` if the module
is already signed or Secure Boot is disabled. Reboot before testing.

**Ubuntu 24.04, 6.8**:

```bash
uname -r
sudo apt install build-essential "linux-headers-$(uname -r)" linux-source-6.8.0
sudo apt install python3-gi gir1.2-gtk-4.0 python3-gi-cairo python3-psutil
bash tools/install_vision.sh
```

- For other kernels, use matching source and headers. You can run
  `bash tools/install_vision.sh --source /path/to/linux`, or pass a distribution
  source tarball or its `drivers/hwmon/nct6683.c`. If you already have a custom fan
  driver, use the source corresponding to that driver; check `modinfo -n nct6683`
  first to avoid overwriting existing fan functionality.
- To build only, run `python3 tools/build_vision.py`, which also supports `--source`.
  With Secure Boot enabled, sign `build/$(uname -r)/nct6683.ko` with a locally trusted
  module signing key, then run `bash tools/install_vision.sh --prepared`. Untrusted
  modules may fail to load.
- The installer places the module in the current kernel's `updates/msi-vision`, adds
  boot-time loading, and grants the `msi-panel` group access to the dedicated
  brightness attribute via udev. It preserves the original module file and does not
  unload the sensor driver while running. **Reboot** after installation. Rebuild after
  switching kernel versions. To remove the module override for the current kernel,
  run `bash tools/install_vision.sh --remove` and reboot.

#### Readback and On-Hardware Testing

First check the driver, node, and permissions. Before testing, make sure the front
display is on and showing an image.

```bash
modinfo -n nct6683
python3 -m msi_control.panel status
python3 -m msi_control.panel test   # temporarily change by ~5%, then try to restore the original byte after 1 second
```

After confirming the reading changes, the screen brightness changes in sync, and it
restores afterward, test Sleep and Wake.

```bash
python3 -m msi_control.panel set 47
python3 -m msi_control.panel off
python3 -m msi_control.panel on
python3 -m msi_control --page display --dashboard
```

With simulation disabled, "Front-Panel Backlight" in the console shows the hardware
readback value. Tap "Sleep" at the bottom of the dashboard, then touch the black
screen or press a key to wake. If the dashboard is not open, use "Wake" in the
console or the `on` command above. Using the same regular account for the CLI and
the console is recommended. If there is no previous brightness record, waking uses
the saved brightness or the default 75%. The reading only confirms EC state; the
actual illumination must be observed on the front display.

If the node is not found, run `bash tools/check_drivers.sh` and
`sudo dmesg | grep -i nct668`. A loaded module does not guarantee the controller
is bound. If the extension detects the controller but no brightness node appears,
`status` reports the EC customer ID from the read-only `vision_customer_id`
parameter. Include that value with the logs. The extension only enables itself for MS-B921, a
matching product name, NCT6687, port base 0xA20, and known MSI customer IDs
(0x200, 0x201, 0x207, 0x20D, 0x029E). If an older extension reports `0x029E` but no
brightness node, rebuild and reinstall the updated extension, then reboot.
Other firmware IDs or ports require separate verification.
Do not write guessed values to a touchscreen, lighting controller, another computer's
EC, or generic fan PWM.

#### Windows Control-Chain Evidence

Local versions are MSI HMI 2.0.2611.1301, API_Engine.dll 3.2026.1106.01, and
CC_Engine_x64.exe 3.0.0.113. The offsets below are RVAs in this CC_Engine build and
may change in other versions.

1. When the MSI HMI slider is released, it sends
   `05 03 01 08 01 00 04 03 <percentage>` through the local service. The Sleep button
   shows a black overlay, saves the brightness, and sends 0; touch restores it.
2. API_Engine takes the 9th byte and sends `HMI;<percentage>` via API_Kernel's
   SendCommand. Local logs show `HMI;47 → HMI;0 → HMI;47`. In Windows PowerShell, run
   `./tools/check_vision_windows.ps1 -WatchSeconds 60` alongside the vendor UI to
   observe commands and registry changes.
3. The SuperIO in `HKLM\SOFTWARE\WOW6432Node\MSI\MSI Center\CC_Engine` is NCT6687D,
   with ECAddress 2592 (0xA20). At 0x08D284, CC_Engine selects EC base + 4, 5, 6,
   corresponding to this machine's page, index, and data ports 0xA24, 0xA25, and
   0xA26.
4. The HMI branch starting at 0x295C92 goes through SuperIOMutex; writes enter
   0x669940 and reads enter 0x42AAF0. The target is page 0x0D, index 0x06. The value
   written is `(percentage * 255 + 50) // 100`. After 10 ms, it reads back, converts
   with `(raw * 100 + 127) // 255`, and updates HMIBrightness.
5. On Linux, only `/sys/class/hwmon/hwmonN/msi_vision_brightness` (0–255) is exposed.
   Writes validate the page, index, and delayed readback. Failures report an error.
   Sleep preserves the raw byte to avoid brightness conversion loss.

## Architecture

```
msi_control/
├── fan.py            # hwmon detection, PWM writes, curve interpolation, FanService background thread
├── stats.py          # Metric collection (psutil + nvidia-smi)
├── i18n.py           # Chinese/English translations, dates, and uptime formatting
├── backlight.py      # DDC/CI backlight
├── panel.py          # MS-B921 dedicated EC backlight, sleep, readback, and CLI
├── display.py        # Front-panel video output (GNOME DisplayConfig)
├── lighting/
│   ├── protocol.py   # OpenRGB SDK encoding/decoding
│   ├── client.py     # TCP client
│   ├── msi761.py     # 1462:921b direct HID
│   ├── hybrid.py     # MSI direct + OpenRGB combined backend
│   ├── effects.py    # Software lighting effect frame calculation
│   └── service.py    # Lighting background service / command queue
└── ui/
    ├── app.py        # Gtk.Application entry
    ├── window.py     # Top navigation + page stack
    ├── hub.py        # Features home
    ├── overview.py   # Performance overview
    ├── lighting.py   # Mystic Light
    ├── fan_page.py   # Cooling Wizard
    ├── display_page.py # AI HMI display
    ├── settings.py   # Settings/permissions/about
    ├── dashboard.py  # Full-screen secondary display dashboard
    ├── widgets.py    # Ring gauges, curve editor, effect cards, previews, etc.
    ├── monitors.py   # GDK monitor enumeration
    └── style.py      # MSI Center-style CSS

tools/fan_probe.py     # CLI fan diagnostics (no GTK)
tools/check_drivers.sh # Read-only HID/hwmon/i2c/GPU check
kernel/vision.h        # nct6683 extension, fixed access to 0x0D06
tools/build_vision.py  # Build extension with local kernel source
tools/install_vision.sh # Optional driver installation
tools/check_vision_windows.ps1 # Windows read-only reference
```

Design notes:

- **The UI never blocks**: network, HID, sysfs, and DDC operations run on worker
  threads; the UI only polls snapshots.
- **Protocol negotiated to version 3**: gets the brightness field while avoiding v4+
  `segments`/`zone_flags` and v6 ACK.
- **Write operations are send-only**: protocol < 6 servers do not reply to write
  packets.
- **No pycairo dependency**: custom controls use GTK4 native `Gsk.Snapshot`.
- **Fans are read-only by default**: you must explicitly switch to "MSI Center Mode"
  to write PWM (only available when the kernel driver allows writes).

## Configuration

`~/.config/msi-control/config.json`:

```json
{
  "host": "127.0.0.1",
  "port": 6742,
  "color": "#FF3B6B",
  "color2": "#00E5FF",
  "brightness": 70,
  "effect": "static",
  "effect_speed": 1.0,
  "lighting_profile": "1",
  "lighting_profiles": {},
  "dashboard_monitor": "",
  "backlight_bus": 16,
  "dashboard_interval": 1.0,
  "auto_start_dashboard": false,
  "auto_start_server": true,
  "use_direct_msi": true,
  "msi_zone_leds": [60, 60, 60, 8],
  "accent": "#39D0FF",
  "fan_control_enabled": false,
  "fan_restore_on_exit": true,
  "fan_preset": "balanced",
  "fan_profile": "1",
  "fan_profiles": {},
  "fan_curves": {
    "1": [[25, 28], [40, 36], [55, 50], [68, 68], [80, 88], [88, 100]]
  },
  "fan_curve_enabled": {"1": true},
  "fan_sources": {"1": "cpu"},
  "fan_min_percent": 18,
  "fan_hysteresis": 2,
  "language": "zh"
}
```

Notes:

- `language` selects the interface language (`"zh"` or `"en"`); it can also be
  changed in the Settings page;
- `fan_curves` keys are hwmon channel numbers (starting from `"1"`), and values are
  lists of `[temperature °C, duty %]`;
- `fan_sources` accepts `"cpu"` (coretemp package temperature) or `"temp1"` / `"temp2"`;
- `fan_control_enabled` defaults to `false`; the app will not take over fans
  automatically on startup;
- when `fan_restore_on_exit` is `true`, the original `pwmN_enable` is restored on exit;
- `lighting_profiles` / `fan_profiles` are maintained automatically by the UI and
  normally do not need to be edited manually.

`msi_zone_leds` maps to the LED counts of JARGB 1/2/3 and JAF channels, affecting the
effective LED count for gradient effects such as Rainbow and Wave (unconfigured slots
always send black).

## Testing

```bash
python3 -m pytest tests -q
```

Tests include:

- An independently implemented OpenRGB protocol 3 mock server (`tests/mock_server.py`);
- Real DDC/CI response samples;
- **Temporary sysfs fan backend tests** (`tests/test_fan.py`): detection, channel
  mapping, PWM writes, auto-mode restoration, curve interpolation, temperature source
  selection, and FanService curve execution.

There are currently 59 tests.

For a headless UI self-check (requires `xvfb`):

```bash
xvfb-run -a msi-control --simulate --page fan --screenshot /tmp/msi-fan.png
```

## FAQ

**OpenRGB does not list the MYSTIC LIGHT device?**

This does not affect usage: the app has a built-in `1462:921b` direct backend, so case
lighting can be controlled as long as the device is present on USB.
How it works: HID feature reports `0x50=289` and `0x51=726` bytes, corresponding to the
761-byte Mystic Light protocol.

**No RPM / no pwm channels on the fan page?**

```bash
sudo modprobe nct6775
sudo modprobe nct6683
sudo modprobe nct6683 force=1   # try this first for Z890 / NCT6687D-R
grep . /sys/class/hwmon/hwmon*/name
ls -l /sys/class/hwmon/hwmon*/pwm*
```

If there is still no `nct6683/nct6687` hwmon device, the Ubuntu 24.04 `nct6683` driver
does not recognize this MSI customer ID; `force=1` usually only enables monitoring
and cannot write PWM.

**Fan page shows "No write permission"?**

First distinguish the two cases:

```bash
ls -l /sys/class/hwmon/hwmon*/pwm*
ls /sys/class/hwmon/hwmon*/pwm*_enable
```

- If `pwmN_enable` exists and only the current user cannot write → permission issue:

```bash
./install.sh
# Re-login, or let the installer grant ACL access
sudo sh ./packaging/msi-fan-permissions
```

- If **there is no `pwmN_enable` and `pwmN` is `-r--r--r--`** → driver limitation;
  installing permission rules will not help; a newer kernel with MSI fan control
  patches is required. The current app automatically shows the read-only reason and
  disables MSI Center Mode.

**Fans are louder after switching to MSI Center Mode?**

Check the lowest curve point, `fan_min_percent`, and the temperature source. Pump
channels are recommended to be at least 55%; using the Performance or Full Speed
presets will noticeably increase fan speed. Click "BIOS Mode" at any time to restore.
(On the Ubuntu 24.04 default kernel this button is usually disabled.)

**Do fans stay at manual values after the app exits?**

A normal exit restores the original automatic mode when `fan_restore_on_exit=true`.
If the app is killed with `kill -9` or power is lost, the firmware keeps the last
written PWM; after reboot, the BIOS takes over again.

**Lighting page says "No Direct mode available"?**

This means the device firmware has no per-LED mode; "Device Built-in Mode" and zone
colors are still available.

**"Monitor Brightness" says a display is unsupported / cannot be adjusted?**

The app enumerates display outputs via EDID and probes MCCS brightness (`VCP 0x10`).
Measured on this machine:

| Output | EDID | Brightness |
| --- | --- | --- |
| `/dev/i2c-16` | W3408SQK (34-inch main display) | ✅ Supported |
| `/dev/i2c-11` | MSI Vision (front-panel small display) | ❌ No DDC/CI response |

Accessing i2c requires read/write permission for the current user; `install.sh` adds
the user to the `i2c` group (re-login required).

**Secondary display full-screen opened on the main monitor?**

On Wayland, the compositor decides output placement. Manually select the target
display on the "AI HMI Display" page; make sure the secondary display is in "Extend",
not "Mirror" mode.

**Can I turn off the front-panel (secondary display) video / backlight?**

- **Video**: the console only allows turning off the corresponding output when MSI
  Vision can be uniquely identified. The CLI operates on `DP-1` by default; use
  status to verify the interface first. It restores automatically when the app exits.
  CLI: `python3 tools/panel_power.py off|on|status`.
- **Backlight**: after installing the MS-B921 extension, use
  "Front-Panel Backlight → Sleep" or `python3 -m msi_control.panel off`.

## Known Limitations

- Linux only (GTK4 + psutil + hwmon); Windows is not supported.
- Fan control depends on the motherboard driver exposing `pwmN` / `pwmN_enable`;
  some motherboards/BIOSes do not expose them.
- Software lighting effects are not retained after the app closes (the color remains
  at the last frame).
- OpenRGB upstream still does not recognize `1462:921b`; this device can only be
  controlled through this app's direct backend.
- The JAF channel is treated as 8 LEDs by default; adjust it in `msi_zone_leds`.
- The front-panel MSI Vision small display does not support DDC brightness; backlight
  control requires separately installing the dedicated driver extension.
- NVIDIA GPU fan control on Linux requires Coolbits; this app only reads the GPU fan
  duty cycle. For case fans, use Cooling Wizard curves (requires kernel driver
  support; otherwise use BIOS curves).
