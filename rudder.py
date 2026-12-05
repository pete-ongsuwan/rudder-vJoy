"""
rudder.py - Logitech Attack 3 -> vJoy feeder.

Rudder: hold button 4 = left, button 5 = right, release = return to center (ramped vJoy Rz).
Aim:    stick X/Y -> vJoy X/Y with a deadzone and an S-curve (soft center), if [aim] enabled = yes.

Requires: vJoy 2.2.x driver (device 1 with the used axes enabled), Python 3.9+, pygame.
    py -m pip install pygame
Settings: configuration.ini next to this script (copy configuration.ini.sample to start).
Run:  py rudder.py --help   (show the command-line options)
      py rudder.py      (Ctrl+C to stop; axes are centered and vJoy released on exit)
      py rudder.py --sweep [rz|x|y]
                        (binding helper: after [sweep] delay, moves one vJoy axis by itself
                         for [sweep] duration, so the game binds the vJoy axis without seeing
                         the physical stick. Default: the rudder axis.)

Do NOT run Joystick Gremlin (activated) at the same time - both would claim vJoy device 1.
"""
import argparse
import configparser
import ctypes
import math
import os
import sys
import time
from dataclasses import dataclass

os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # read stick while game has focus
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
import pygame  # noqa: E402

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "configuration.ini")

AXIS_MIN, AXIS_MAX = 0x0001, 0x8000
VJD_STAT_OWN, VJD_STAT_FREE = 0, 1
AXIS_NAMES = {0x30: "X", 0x31: "Y", 0x32: "Z", 0x33: "Rx", 0x34: "Ry", 0x35: "Rz",
              0x36: "Slider", 0x37: "Dial"}
VJOY_MAX_DEVICES = 16


@dataclass(frozen=True)
class Config:
    dll: str
    device_id: int
    axis: int               # HID usage of the rudder axis, e.g. 0x35 for Rz
    joy_name: str
    btn_left: int           # pygame index (0-based)
    btn_right: int
    max_deflection: float
    ramp_time: float
    return_time: float
    loop_hz: int
    aim_enabled: bool
    aim_in_x: int           # pygame axis index (0-based)
    aim_in_y: int
    aim_out_x: int          # HID usage
    aim_out_y: int
    aim_smoothing: float    # low-pass time constant in seconds, 0 = off
    aim_deadzone: float
    aim_expo: float
    aim_invert_x: bool
    aim_invert_y: bool
    sweep_delay: float
    sweep_duration: float

    @property
    def driven_axes(self):
        """HID usages of every vJoy axis this program writes."""
        if self.aim_enabled:
            return [self.axis, self.aim_out_x, self.aim_out_y]
        return [self.axis]


def to_raw(v: float) -> int:
    """Map -1..+1 to the vJoy axis range 1..32768."""
    v = max(-1.0, min(1.0, v))
    return int(round(AXIS_MIN + (v + 1.0) / 2.0 * (AXIS_MAX - AXIS_MIN)))


def shape(x: float, deadzone: float, expo: float) -> float:
    """Deadzone, then S-curve: out = (1 - expo) * x + expo * x^3. Full stick stays full output."""
    a = abs(x)
    if a <= deadzone:
        return 0.0
    a = min((a - deadzone) / (1.0 - deadzone), 1.0)
    a = (1.0 - expo) * a + expo * a ** 3
    return math.copysign(a, x)


def die(msg: str) -> None:
    print("ERROR: " + msg)
    sys.exit(1)


def load_config() -> Config:
    """Read configuration.ini. Every key is required; stop with a clear error otherwise."""
    if not os.path.isfile(CONFIG_FILE):
        die("%s not found - copy configuration.ini.sample to configuration.ini." % CONFIG_FILE)
    cp = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";",))
    try:
        cp.read(CONFIG_FILE, encoding="utf-8")
    except configparser.Error as exc:
        die("Cannot read configuration.ini: %s" % exc)

    def get(section, key, convert, valid=lambda v: True, rule=""):
        if not cp.has_section(section):
            die("configuration.ini: section [%s] is missing." % section)
        if not cp.has_option(section, key):
            die("configuration.ini: [%s] %s is missing." % (section, key))
        text = cp.get(section, key).strip()
        if not text:
            die("configuration.ini: [%s] %s is empty." % (section, key))
        try:
            value = convert(text)
        except ValueError:
            die("configuration.ini: [%s] %s = %s is not a valid %s."
                % (section, key, text, convert.__name__))
        if not valid(value):
            die("configuration.ini: [%s] %s = %s, must be %s." % (section, key, text, rule))
        return value

    usages = {name.lower(): usage for usage, name in AXIS_NAMES.items()}

    def get_axis(section, key):
        text = get(section, key, str, lambda v: v.lower() in usages,
                   "one of " + ", ".join(AXIS_NAMES.values()))
        return usages[text.lower()]

    def get_yes_no(section, key):
        return get(section, key, str, lambda v: v.lower() in ("yes", "no"),
                   "yes or no").lower() == "yes"

    axis = get_axis("vjoy", "axis")

    btn_left = get("joystick", "button_left", int, lambda v: v >= 1, "1 or more")
    btn_right = get("joystick", "button_right", int,
                    lambda v: v >= 1 and v != btn_left, "1 or more and not the same as button_left")

    aim_enabled = get_yes_no("aim", "enabled")
    aim_in_x = get("aim", "axis_x", int, lambda v: v >= 1, "1 or more")
    aim_in_y = get("aim", "axis_y", int, lambda v: v >= 1 and v != aim_in_x,
                   "1 or more and not the same as axis_x")
    aim_out_x = get_axis("aim", "vjoy_axis_x")
    aim_out_y = get_axis("aim", "vjoy_axis_y")
    if aim_enabled:
        if aim_out_x == aim_out_y:
            die("configuration.ini: [aim] vjoy_axis_x and vjoy_axis_y must be different.")
        if axis in (aim_out_x, aim_out_y):
            die("configuration.ini: [aim] vjoy_axis_x / vjoy_axis_y must not be the rudder "
                "axis ([vjoy] axis = %s)." % AXIS_NAMES[axis])

    return Config(
        dll=get("vjoy", "dll", str),
        device_id=get("vjoy", "device_id", int, lambda v: 1 <= v <= VJOY_MAX_DEVICES,
                      "1..%d" % VJOY_MAX_DEVICES),
        axis=axis,
        joy_name=get("joystick", "name", str),
        btn_left=btn_left - 1,
        btn_right=btn_right - 1,
        max_deflection=get("rudder", "max_deflection", float, lambda v: 0 < v <= 1,
                           "more than 0 and at most 1"),
        ramp_time=get("rudder", "ramp_time", float, lambda v: v > 0, "more than 0"),
        return_time=get("rudder", "return_time", float, lambda v: v > 0, "more than 0"),
        loop_hz=get("rudder", "loop_hz", int, lambda v: v > 0, "more than 0"),
        aim_enabled=aim_enabled,
        aim_in_x=aim_in_x - 1,
        aim_in_y=aim_in_y - 1,
        aim_out_x=aim_out_x,
        aim_out_y=aim_out_y,
        aim_smoothing=get("aim", "smoothing", float, lambda v: 0 <= v <= 1, "0..1"),
        aim_deadzone=get("aim", "deadzone", float, lambda v: 0 <= v <= 0.5, "0..0.5"),
        aim_expo=get("aim", "expo", float, lambda v: 0 <= v <= 1, "0..1"),
        aim_invert_x=get_yes_no("aim", "invert_x"),
        aim_invert_y=get_yes_no("aim", "invert_y"),
        sweep_delay=get("sweep", "delay", float, lambda v: v >= 0, "0 or more"),
        sweep_duration=get("sweep", "duration", float, lambda v: v > 0, "more than 0"),
    )


def parse_args() -> argparse.Namespace:
    """Command line. Parsed before the settings are read, so --help works without them."""
    parser = argparse.ArgumentParser(
        prog="rudder.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Joystick -> vJoy feeder.\n"
                    "  Rudder: two buttons -> ramped, self-centering vJoy axis (Rz by default).\n"
                    "  Aim:    stick X/Y -> vJoy X/Y with smoothing, deadzone and S-curve\n"
                    "          (if [aim] enabled = yes).",
        epilog="Settings: %s\n"
               "Press Ctrl+C to stop. All driven axes are centered and vJoy is released."
               % CONFIG_FILE)
    parser.add_argument(
        "--sweep", nargs="?", const="", default=None, metavar="AXIS",
        help="binding helper: after [sweep] delay, move one vJoy axis by itself for "
             "[sweep] duration, so the game binds the vJoy axis and not the physical "
             "stick. AXIS is a vJoy axis this program drives, e.g. rz, x or y. "
             "Default: the rudder axis. Then continue with normal control.")
    return parser.parse_args()


def sweep_target(cfg: Config, name):
    """Return the HID usage for --sweep [AXIS], or None without --sweep."""
    if name is None:
        return None
    if name == "":
        return cfg.axis
    for usage in cfg.driven_axes:
        if AXIS_NAMES[usage].lower() == name.lower():
            return usage
    die("--sweep %s: not a vJoy axis this program drives. Use one of: %s."
        % (name, ", ".join(AXIS_NAMES[u] for u in cfg.driven_axes)))


def open_vjoy(cfg: Config):
    if not os.path.isfile(cfg.dll):
        die("vJoyInterface.dll not found at " + cfg.dll
            + " - edit [vjoy] dll in configuration.ini.")
    vj = ctypes.WinDLL(cfg.dll)
    vj.vJoyEnabled.restype = ctypes.c_bool
    vj.GetVJDStatus.argtypes = [ctypes.c_uint]
    vj.GetVJDAxisExist.argtypes = [ctypes.c_uint, ctypes.c_uint]
    vj.AcquireVJD.argtypes = [ctypes.c_uint]
    vj.AcquireVJD.restype = ctypes.c_bool
    vj.RelinquishVJD.argtypes = [ctypes.c_uint]
    vj.SetAxis.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_uint]
    vj.SetAxis.restype = ctypes.c_bool

    if not vj.vJoyEnabled():
        die("vJoy driver is not enabled.")
    status = vj.GetVJDStatus(cfg.device_id)
    if status not in (VJD_STAT_OWN, VJD_STAT_FREE):
        die("vJoy device %d is busy (Gremlin/Feeder running?) or missing. status=%d"
            % (cfg.device_id, status))
    for usage in cfg.driven_axes:
        if not vj.GetVJDAxisExist(cfg.device_id, usage):
            die("vJoy device %d has no %s axis - enable it in Configure vJoy."
                % (cfg.device_id, AXIS_NAMES[usage]))
    if not vj.AcquireVJD(cfg.device_id):
        die("Could not acquire vJoy device %d." % cfg.device_id)
    return vj


def open_stick(cfg: Config):
    pygame.init()
    for i in range(pygame.joystick.get_count()):
        js = pygame.joystick.Joystick(i)
        js.init()
        if cfg.joy_name.lower() in js.get_name().lower():
            print("Using: %s (%d buttons, %d axes)"
                  % (js.get_name(), js.get_numbuttons(), js.get_numaxes()))
            highest = max(cfg.btn_left, cfg.btn_right) + 1
            if highest > js.get_numbuttons():
                die("Button %d does not exist on this joystick - edit [joystick] in "
                    "configuration.ini." % highest)
            if cfg.aim_enabled:
                highest = max(cfg.aim_in_x, cfg.aim_in_y) + 1
                if highest > js.get_numaxes():
                    die("Axis %d does not exist on this joystick - edit [aim] axis_x / "
                        "axis_y in configuration.ini." % highest)
            return js
    die("Joystick containing '%s' not found." % cfg.joy_name)


def sweep(vj, cfg: Config, usage: int) -> None:
    """Move one axis back and forth automatically so the game can bind it."""
    name = AXIS_NAMES[usage]
    amplitude = cfg.max_deflection if usage == cfg.axis else 1.0
    print("[SWEEP] click the %s binding field in the game now. Sweep starts in %.0f s..."
          % (name, cfg.sweep_delay))
    time.sleep(cfg.sweep_delay)
    print("[SWEEP] moving %s for %.0f s..." % (name, cfg.sweep_duration))
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < cfg.sweep_duration:
        phase = (time.perf_counter() - t0) % 2.0          # 2 s cycle
        v = (phase - 0.5) if phase < 1.0 else (1.5 - phase)  # triangle wave -0.5..+0.5
        vj.SetAxis(to_raw(v * 2.0 * amplitude), cfg.device_id, usage)
        time.sleep(0.01)
    vj.SetAxis(to_raw(0.0), cfg.device_id, usage)
    print("[SWEEP] done, %s centered. Continuing with normal control." % name)


def main() -> None:
    args = parse_args()
    cfg = load_config()
    target_axis = sweep_target(cfg, args.sweep)
    vj = open_vjoy(cfg)
    js = open_stick(cfg)
    print("Rudder: button %d left, button %d right -> vJoy %s"
          % (cfg.btn_left + 1, cfg.btn_right + 1, AXIS_NAMES[cfg.axis]))
    print("        Max. Deflection: %.2f, Ramp: %.2fs, Return: %.2fs"
          % (cfg.max_deflection, cfg.ramp_time, cfg.return_time))
    if cfg.aim_enabled:
        print("Aim:    stick axis %d -> vJoy %s%s, stick axis %d -> vJoy %s%s"
              % (cfg.aim_in_x + 1, AXIS_NAMES[cfg.aim_out_x],
                 " (inverted)" if cfg.aim_invert_x else "",
                 cfg.aim_in_y + 1, AXIS_NAMES[cfg.aim_out_y],
                 " (inverted)" if cfg.aim_invert_y else ""))
        print("        Smoothing: %s, Deadzone: %.2f, Expo: %.2f"
              % ("%.3fs" % cfg.aim_smoothing if cfg.aim_smoothing > 0 else "off",
                 cfg.aim_deadzone, cfg.aim_expo))
    else:
        print("Aim:    off")
    print("vJoy device %d" % cfg.device_id)
    center = to_raw(0.0)
    for usage in cfg.driven_axes:
        vj.SetAxis(center, cfg.device_id, usage)
    if target_axis is not None:
        sweep(vj, cfg, target_axis)

    ramp_rate = cfg.max_deflection / cfg.ramp_time      # units per second
    return_rate = cfg.max_deflection / cfg.return_time
    period = 1.0 / cfg.loop_hz
    value = 0.0
    if cfg.aim_enabled:
        pygame.event.pump()   # start the filter at the current stick position
        aim_x = js.get_axis(cfg.aim_in_x)
        aim_y = js.get_axis(cfg.aim_in_y)
    last = time.perf_counter()
    print("Feeder running.")
    print("Ctrl+C to stop.")

    try:
        while True:
            pygame.event.pump()
            left = js.get_button(cfg.btn_left)
            right = js.get_button(cfg.btn_right)

            now = time.perf_counter()
            elapsed = now - last
            last = now

            if left and not right:
                target = -cfg.max_deflection
            elif right and not left:
                target = cfg.max_deflection
            else:
                target = 0.0

            # Ramp out slowly; return to center (or reverse through center) quickly.
            rate = return_rate if (target == 0.0 or value * target < 0) else ramp_rate
            step = rate * elapsed
            if value < target:
                value = min(value + step, target)
            elif value > target:
                value = max(value - step, target)

            vj.SetAxis(to_raw(value), cfg.device_id, cfg.axis)

            if cfg.aim_enabled:
                # Low-pass (exponential moving average) on the raw stick, based on real
                # elapsed time, so it behaves the same at any loop_hz.
                if cfg.aim_smoothing > 0:
                    alpha = 1.0 - math.exp(-elapsed / cfg.aim_smoothing)
                else:
                    alpha = 1.0
                aim_x += alpha * (js.get_axis(cfg.aim_in_x) - aim_x)
                aim_y += alpha * (js.get_axis(cfg.aim_in_y) - aim_y)
                x = shape(aim_x, cfg.aim_deadzone, cfg.aim_expo)
                y = shape(aim_y, cfg.aim_deadzone, cfg.aim_expo)
                vj.SetAxis(to_raw(-x if cfg.aim_invert_x else x), cfg.device_id, cfg.aim_out_x)
                vj.SetAxis(to_raw(-y if cfg.aim_invert_y else y), cfg.device_id, cfg.aim_out_y)

            time.sleep(period)
    except KeyboardInterrupt:
        pass
    except pygame.error as exc:
        print("Joystick error (disconnected?): %s" % exc)
    finally:
        for usage in cfg.driven_axes:
            vj.SetAxis(center, cfg.device_id, usage)
        vj.RelinquishVJD(cfg.device_id)
        pygame.quit()
        print("Stopped. Axes centered, vJoy released.")


if __name__ == "__main__":
    main()
