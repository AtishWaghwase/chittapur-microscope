# Chittapur Microscope Kiosk

A museum-exhibit video player that runs on a Raspberry Pi 5. Six hall-effect
sensors (one per slide / artifact slot) are read by an ESP32, which talks to
the Pi over USB serial. When a magnet latches a sensor, the matching video
plays full-screen and the corresponding section of an addressable LED strip
lights up bright; when the magnet is removed (or a different sensor is
latched), the strip goes back to "all dim" and the screensaver resumes after
the video finishes.

```
   Magnet  ┌─────────┐  USB serial   ┌──────────┐  HDMI  ┌────────┐
   ──────▶ │ Hall x6 │──────────────▶│ Raspberry │───────▶│ Screen │
           │  ESP32  │   TRIG:N\n    │   Pi 5   │        └────────┘
           │ + LEDs  │               │  player  │
           └─────────┘               └──────────┘
```

---

## Hardware

| Part            | Detail                                            |
| --------------- | ------------------------------------------------- |
| Pi              | Raspberry Pi 5, Pi OS Bookworm (Wayland desktop)  |
| Display         | Any HDMI display                                  |
| MCU             | ESP32, connected to the Pi via USB serial         |
| Hall sensors    | 6× active-low (magnet → GND), on GPIO 13/14/25/26/27/33, `INPUT_PULLUP` |
| LED strip       | WS2812/NeoPixel, 96 LEDs total, data on GPIO 4    |
| LED layout      | 6 sections × 16 LEDs (section *N* = LEDs `N*16 .. N*16+15`) |

Hall sensor → video index (and matching LED section) map:

| Sensor # | ESP pin | LED section | Pi video index | Keyboard key |
| -------- | ------- | ----------- | -------------- | ------------ |
| 1        | 13      | 0           | 0              | `1`          |
| 2        | 14      | 1           | 1              | `2`          |
| 3        | 25      | 2           | 2              | `3`          |
| 4        | 26      | 3           | 3              | `4`          |
| 5        | 27      | 4           | 4              | `5`          |
| 6        | 33      | 5           | 5              | `6`          |

---

## Visitor flow

1. Screensaver loops on screen, LED strip is uniformly dim white.
2. Visitor places a magnet on slot *N*. The matching LED section glows
   bright, and video *N* plays full-screen.
3. When the video finishes, the screensaver returns. The LED section
   stays bright as long as the magnet is still physically on slot *N*;
   once removed, the strip goes back to all-dim.
4. **Replaying the same exhibit requires a different magnet first.**
   Once video *N* has played, sensor *N* is muted until any other sensor
   latches in between — so a visitor leaving their magnet on the slot
   won't trigger a repeat. Lifting and re-placing the same magnet on the
   same slot also does nothing.
5. A minimum of 2 s separates one switch from the next. Magnets placed
   *during* that window aren't lost — as soon as the gate re-opens, a
   still-latched magnet on a different slot fires immediately.

---

## Software setup (one time)

```bash
# 1. System packages (PEP 668 — apt is preferred over pip here)
sudo apt update
sudo apt install python3-vlc python3-evdev python3-serial vlc ffmpeg

# 2. User needs access to the keyboard event device and the ESP serial port
sudo usermod -aG input,dialout "$USER"
# Log out and back in (or reboot) for group membership to take effect.

# 3. Drop videos into ./videos/ — see "Videos" below.
```

### Videos

Put your videos in `chittapur-microscope/videos/`:

- Six trigger videos in **alphabetical order** map to sensors 1–6.
  e.g. `01_amphibole.mp4`, `02_calcite.mp4`, … `06_quartz.mp4`.
- `screensaver.mp4` (or `idle.mp4`) plays on loop between triggers. If
  neither is present, the player generates a black fallback via `ffmpeg`.

Supported extensions: `.mp4 .mkv .mov .m4v .avi`.

### ESP32 firmware

The sketch is at `firmware/hall_video_trigger/hall_video_trigger.ino`.

1. Install **Adafruit NeoPixel** from the Arduino library manager.
2. Select your ESP32 board, plug it into the Pi (or your dev machine), upload.
3. Open the Arduino serial monitor at **115200 baud** to sanity-check —
   you should see `READY` on boot and `TRIG:<n>` each time a magnet latches.

Serial protocol (one direction, ESP → Pi):

| Line          | Meaning                                                          |
| ------------- | ---------------------------------------------------------------- |
| `READY`       | Firmware booted.                                                 |
| `TRIG:1`–`6`  | Sensor *N* just latched, isn't the last-triggered sensor, and passed the 2 s gate. |

The firmware owns the switching rules — same-sensor suppression and the 2 s
minimum-gap. The Pi-side player trusts every `TRIG:` line it receives and
uses `force=True` to bypass its own redundant cooldown.

---

## Autostart on boot

Already wired up. The file `~/.config/autostart/chittapur-microscope.desktop`
launches `play.sh` once the desktop session comes up. This requires
**desktop autologin** so a graphical session exists at boot:

```bash
sudo raspi-config
# System Options → Boot / Auto Login → Desktop Autologin
```

`play.sh` wraps `player.py` in a restart loop and logs everything to
`/tmp/chittapur-microscope.log`. If `player.py` crashes, it relaunches after
2 s. The log is wiped on reboot, so each boot starts fresh.

To disable autostart later:

```bash
rm ~/.config/autostart/chittapur-microscope.desktop
```

---

## Running and stopping

### Manual start (from a local terminal)

```bash
cd ~/Desktop/chittapur-microscope
./play.sh
```

### Stop the kiosk

From **anywhere** (SSH or local terminal):

```bash
~/Desktop/chittapur-microscope/stop.sh
```

From a keyboard physically plugged into the Pi:

- **`Ctrl + Q`** — clean exit, `play.sh` writes the stop file and won't relaunch.

### Watching the live log

```bash
tail -f /tmp/chittapur-microscope.log
```

---

## SSH access

SSH is enabled in `sudo raspi-config` → Interface Options → SSH. Once on,
log in with `ssh hosmane@<pi-ip>` and use `stop.sh` / `play.sh` as above.
Tip: `sudo systemctl status ssh` to confirm the daemon is running.

---

## Keyboard shortcuts (kiosk keyboard)

| Key       | Action                                              |
| --------- | --------------------------------------------------- |
| `1`–`6`   | Trigger video 1–6 (bypasses the hall-effect path).  |
| `7`–`9`   | Trigger videos 7–9 if extra files are present.      |
| `Ctrl+Q`  | Quit the player (clean shutdown, no restart).       |

Keyboard triggers do **not** light up the LED strip — only hall sensors do,
since the ESP32 owns the LED state.

---

## Troubleshooting

**Hall sensors don't trigger anything**

- Confirm `/dev/ttyUSB0` or `/dev/ttyACM0` exists: `ls /dev/tty*`.
- Make sure your user is in the `dialout` group: `groups`.
- Watch the Pi log: `tail -f /tmp/chittapur-microscope.log` — you should
  see `Hall sensors: listening on /dev/ttyUSB0 @ 115200` on startup and
  `HALL sensor N → video N` on each latch.
- Plug the ESP32 into Arduino serial monitor (close the player first) and
  confirm `TRIG:<n>` appears when you wave a magnet.

**LEDs don't change**

- The ESP32 owns the LEDs. If video plays but LEDs don't update, the
  serial connection is fine but the NeoPixel data line / power is the
  suspect. Check the strip's 5 V and ground; check pin 4 wiring.

**Screen is black after boot**

- The desktop session hasn't started — check that Desktop Autologin is
  enabled (see "Autostart on boot").
- Check `/tmp/chittapur-microscope.log`; if it shows
  `no keyboard found`, plug any USB keyboard in once and reboot, or add
  your user to the `input` group.

**"externally-managed-environment" on `pip install`**

- That's PEP 668 on Pi OS Bookworm. Use `apt install python3-…` instead
  (see "Software setup"). `requirements.txt` is only for reference if you
  prefer a venv.

---

## Files in this repo

```
chittapur-microscope/
├── player.py               # Main player: VLC + keyboard + serial hall reader
├── play.sh                 # Boot launcher / restart loop wrapper
├── stop.sh                 # Stop everything from anywhere
├── requirements.txt        # Reference pip pins (apt is preferred on Pi)
├── read_rfid.py            # Standalone RC522 debug tool (legacy, unused)
├── videos/                 # Drop video files here
└── firmware/
    └── hall_video_trigger/
        └── hall_video_trigger.ino   # ESP32 sketch
```
