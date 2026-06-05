#!/usr/bin/env python3
"""
Museum exhibit video player.

Keys 1–9 immediately trigger the corresponding indexed video (alphabetical
order, excluding screensaver.mp4 and idle.mp4). After playback finishes,
returns to screensaver.mp4 (falls back to idle.mp4, then a generated black
screen if neither file exists).
"""

import glob
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import vlc
except ImportError:
    sys.exit("python-vlc not installed — run: pip install python-vlc")

try:
    from evdev import InputDevice, ecodes
except ImportError:
    sys.exit("evdev not installed — run: pip install evdev")

try:
    import serial
    _SERIAL_AVAILABLE = True
except ImportError as _serial_import_error:
    _SERIAL_AVAILABLE = False

SCRIPT_DIR = Path(__file__).parent
VIDEO_DIR = SCRIPT_DIR / "videos"

VLC_ARGS = [
    "--avcodec-hw=any",
    "--vout=gles2",
    "--sub-source=logo",
    "--no-osd",
    "--no-video-title-show",
    "--no-audio-time-stretch",
    "--quiet",
]

VIDEO_EXTENSIONS = ("*.mp4", "*.mkv", "*.mov", "*.m4v", "*.avi")

# ESP32 serial: 6 hall sensors → video indices 0–5.
HALL_BAUD = 115200
HALL_DEVICE_GLOBS = ("/dev/ttyUSB*", "/dev/ttyACM*")

TRIGGER_KEYS = {
    ecodes.KEY_1: 0,
    ecodes.KEY_2: 1,
    ecodes.KEY_3: 2,
    ecodes.KEY_4: 3,
    ecodes.KEY_5: 4,
    ecodes.KEY_6: 5,
    ecodes.KEY_7: 6,
    ecodes.KEY_8: 7,
    ecodes.KEY_9: 8,
}

SETTLE   = 0.05  # black hold duration between stop and next play
COOLDOWN = 2.0   # seconds before next trigger is accepted


class VideoPlayer:
    def __init__(self, videos: list[Path], idle_path: Path, overlay_path: Path):
        self.videos = videos
        self.idle_path = idle_path
        self._lock = threading.Lock()
        self._state = "idle"
        self._current_index = None  # index of the exhibit video currently playing
        self._version = 0
        self._cooldown_until = 0.0
        # One transition at a time; non-blocking acquire used as a guard.
        self._transition_lock = threading.Lock()

        self._instance = vlc.Instance(VLC_ARGS)
        self._player = self._instance.media_player_new()
        self._player.set_fullscreen(True)

        # Black logo overlay used for fade-to-black transitions.
        # Opacity 255 = fully opaque black, 0 = transparent (video visible).
        # The overlay lives on the player, not the media, so it survives set_media().
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_enable, 1)
        self._player.video_set_logo_string(vlc.VideoLogoOption.logo_file, str(overlay_path))
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_x, 0)
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_y, 0)
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_opacity, 255)

        self._player.event_manager().event_attach(
            vlc.EventType.MediaPlayerEndReached, self._on_end_reached
        )

    # ------------------------------------------------------------------
    # Overlay helpers
    # ------------------------------------------------------------------

    def _black(self):
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_opacity, 255)

    def _show(self):
        self._player.video_set_logo_int(vlc.VideoLogoOption.logo_opacity, 0)

    # ------------------------------------------------------------------
    # Internal state helpers (self._lock must be held where noted)
    # ------------------------------------------------------------------

    def _make_media(self, path: Path, loop: bool = False) -> vlc.Media:
        m = self._instance.media_new(str(path))
        if loop:
            m.add_option("input-repeat=65535")
        return m

    def _switch_media(self, path: Path, loop: bool = False):
        """Set new media and play. Caller must hold self._lock."""
        self._version += 1
        self._player.set_media(self._make_media(path, loop=loop))
        self._player.play()

    def _on_end_reached(self, event):
        with self._lock:
            ver = self._version
        threading.Thread(target=self._do_return_to_idle, args=(ver,), daemon=True).start()

    # ------------------------------------------------------------------
    # Transition workers (run on daemon threads)
    # ------------------------------------------------------------------

    def _do_trigger(self, index: int):
        if not self._transition_lock.acquire(blocking=False):
            return
        try:
            path = self.videos[index]
            self._black()
            self._player.pause()
            time.sleep(SETTLE)
            with self._lock:
                self._state = "triggered"
                self._current_index = index
                self._switch_media(path)
            self._show()
            logging.info("[%d] %s", index + 1, path.name)
        finally:
            self._transition_lock.release()

    def _do_return_to_idle(self, ver: int):
        if not self._transition_lock.acquire(blocking=False):
            return
        try:
            with self._lock:
                if self._version != ver:
                    return  # superseded by a newer trigger
            self._black()
            time.sleep(SETTLE)
            with self._lock:
                if self._version != ver:
                    return
                self._state = "idle"
                self._current_index = None
                self._switch_media(self.idle_path, loop=True)
            self._show()
        finally:
            self._transition_lock.release()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        # Logo already at opacity 255 (fully black) from __init__.
        with self._lock:
            self._state = "idle"
            self._switch_media(self.idle_path, loop=True)
        time.sleep(SETTLE)
        self._show()

    def trigger(self, index: int, force: bool = False):
        if not force and time.monotonic() < self._cooldown_until:
            return
        if index >= len(self.videos):
            logging.warning("No video at index %d (only %d loaded)", index + 1, len(self.videos))
            return
        self._cooldown_until = time.monotonic() + COOLDOWN
        threading.Thread(target=self._do_trigger, args=(index,), daemon=True).start()

    def stop(self):
        self._player.stop()
        self._instance.release()


# ------------------------------------------------------------------
# Device / path helpers
# ------------------------------------------------------------------

def find_keyboard() -> InputDevice | None:
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            dev = InputDevice(path)
            caps = dev.capabilities()
            keys = caps.get(ecodes.EV_KEY, [])
            has_keyboard_keys = (
                ecodes.KEY_A in keys
                and ecodes.KEY_Z in keys
                and ecodes.KEY_SPACE in keys
            )
            is_mouse = ecodes.EV_REL in caps
            if has_keyboard_keys and not is_mouse:
                return dev
        except (PermissionError, OSError):
            continue
    return None


def ensure_black_overlay() -> Path:
    png = Path("/tmp/black_overlay.png")
    if not png.exists():
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "color=c=black:s=3840x2160:r=1",
                "-vframes", "1", str(png),
            ],
            check=True,
            capture_output=True,
        )
    return png


def ensure_idle_video(video_dir: Path) -> Path:
    # Priority 1: screensaver.mp4 — looping video screensaver.
    screensaver = video_dir / "screensaver.mp4"
    if screensaver.exists():
        logging.info("Using screensaver.mp4 as idle video")
        return screensaver

    # Priority 2: idle.mp4 — legacy name, or a static-image replacement.
    idle = video_dir / "idle.mp4"
    if idle.exists():
        logging.info("Using idle.mp4 as idle video")
        return idle

    # Priority 3: generated black screen — fallback when neither file exists.
    black = Path("/tmp/black_idle.mp4")
    if not black.exists():
        logging.info("No screensaver.mp4 or idle.mp4 found — generating black fallback via ffmpeg")
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", "color=c=black:s=1920x1080:r=25",
                "-t", "1", "-c:v", "libx264", "-an", str(black),
            ],
            check=True,
            capture_output=True,
        )
    return black


# ------------------------------------------------------------------
# Hall-sensor reader (ESP32 over USB serial)
# ------------------------------------------------------------------
#
# Protocol: ESP32 sends one ASCII line `TRIG:<n>\n` (n = 1..6) every time a
# hall sensor latches and passes the firmware's 2s switch-gate.  Anything
# else printed by the firmware (boot banner, debug) is logged and ignored.
#
# The firmware owns the 2s minimum-gap rule, so triggers received here use
# force=True — the Pi-side COOLDOWN would otherwise discard a legitimate
# switch landing inside its own window.

def _find_hall_serial():
    candidates = []
    for pattern in HALL_DEVICE_GLOBS:
        candidates.extend(glob.glob(pattern))
    for path in sorted(candidates):
        try:
            return serial.Serial(path, HALL_BAUD, timeout=1)
        except (serial.SerialException, OSError) as e:
            logging.debug("Could not open %s: %s", path, e)
    return None


def hall_loop(player: "VideoPlayer"):
    if not _SERIAL_AVAILABLE:
        logging.warning("pyserial not available — hall sensors disabled (%s)",
                        _serial_import_error)
        return

    ser = _find_hall_serial()
    if ser is None:
        logging.warning("No ESP32 serial device found on %s — hall sensors disabled",
                        ", ".join(HALL_DEVICE_GLOBS))
        return
    logging.info("Hall sensors: listening on %s @ %d", ser.port, HALL_BAUD)

    try:
        while True:
            try:
                raw = ser.readline()
            except serial.SerialException as e:
                logging.error("Serial read error: %s — retrying in 1s", e)
                time.sleep(1)
                continue
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            if not line.startswith("TRIG:"):
                logging.debug("ESP: %s", line)
                continue
            try:
                n = int(line[5:])
            except ValueError:
                logging.debug("Bad TRIG line: %r", line)
                continue
            if not 1 <= n <= 6:
                logging.warning("TRIG out of range: %d", n)
                continue
            idx = n - 1
            logging.info("HALL sensor %d → video %d", n, idx + 1)
            player.trigger(idx, force=True)
    except Exception:
        logging.exception("hall loop error")
    finally:
        try:
            ser.close()
        except Exception:
            pass


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    if not VIDEO_DIR.is_dir():
        sys.exit(f"error: video directory not found: {VIDEO_DIR}")

    _SCREENSAVER_NAMES = {"idle.mp4", "screensaver.mp4"}
    videos = sorted(
        p
        for ext in VIDEO_EXTENSIONS
        for p in VIDEO_DIR.glob(ext)
        if p.name.lower() not in _SCREENSAVER_NAMES
    )

    if not videos:
        sys.exit(f"error: no video files found in {VIDEO_DIR}")

    logging.info("Loaded %d video(s):", len(videos))
    for i, v in enumerate(videos, 1):
        logging.info("  %d: %s", i, v.name)

    idle_path = ensure_idle_video(VIDEO_DIR)
    logging.info("Idle: %s", idle_path.name)

    overlay_path = ensure_black_overlay()

    kbd = find_keyboard()
    if kbd is None:
        sys.exit(
            "error: no keyboard found — check /dev/input/ permissions\n"
            "       (user must be in the 'input' group: sudo usermod -aG input $USER)"
        )
    logging.info("Keyboard: %s (%s)", kbd.name, kbd.path)

    player = VideoPlayer(videos, idle_path, overlay_path)
    player.start()

    threading.Thread(target=hall_loop, args=(player,), daemon=True, name="hall").start()

    logging.info(
        "Ready — press 1–%d or latch a hall sensor to trigger a video. "
        "Ctrl+Q on the kiosk keyboard (or Ctrl+C / ./stop.sh from SSH) to quit.",
        min(len(videos), 9),
    )

    ctrl_held = False
    try:
        for event in kbd.read_loop():
            if event.type != ecodes.EV_KEY:
                continue
            # Track Ctrl state across press (1) / repeat (2) / release (0).
            if event.code in (ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL):
                ctrl_held = event.value != 0
                continue
            if event.value != 1:  # only act on key-down for everything else
                continue
            if event.code == ecodes.KEY_Q and ctrl_held:
                logging.info("Ctrl+Q pressed — exiting.")
                break
            idx = TRIGGER_KEYS.get(event.code)
            if idx is not None:
                player.trigger(idx)
    except KeyboardInterrupt:
        pass
    finally:
        player.stop()
        logging.info("Stopped.")


if __name__ == "__main__":
    main()
