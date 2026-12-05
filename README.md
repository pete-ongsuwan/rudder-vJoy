# rudder-vJoy

Turns two buttons on a hardware joystick into a rudder axis on a vJoy virtual joystick. It can also pass the stick's X/Y axes to vJoy with a soft center, for more precise aiming.

- Hold the **left** button: the rudder moves smoothly to the left.
- Hold the **right** button: the rudder moves smoothly to the right.
- Release the button: the rudder returns to center.

By default, buttons 4 and 5 of a Logitech Attack 3 drive the **Rz** axis of vJoy device 1. Games then see vJoy Rz as a normal analog rudder axis. This is useful for a stick with no twist axis and no rudder pedals.

**Aim (optional):** the stick's X and Y axes are sent to vJoy **X** and **Y** through an S-curve. Small movements near center become smaller, so fine aiming is easier. Full stick still gives full output.

Tested on Windows 11 with vJoy v2.2.2.0 and a Logitech Attack 3, in IL-2 Sturmovik: Cliffs of Dover Blitz.

## Requirements

- Windows (the script uses the vJoy Windows DLL)
- vJoy 2.2.x driver
- Python 3.9 or later, with the `py` launcher
- [pygame](https://www.pygame.org/)
- A hardware joystick with at least two buttons

## Setup

1. **Install vJoy** and restart Windows if the installer asks.
2. **Configure vJoy.** Open **Configure vJoy**, select device **1**, enable the **Rz** axis (and **X** and **Y** if you use aim), and click **Apply**.
3. **Install pygame:**
   ```
   py -m pip install pygame
   ```
4. **Create your settings file.** In the project folder, run:
   ```
   copy configuration.ini.sample configuration.ini
   ```
5. **Edit `configuration.ini`** if your setup is different from the default. Each setting has a comment in the file. The main ones are:

   | Setting | Default | Meaning |
   |---|---|---|
   | `[vjoy] dll` | `C:\Program Files\vJoy\x64\vJoyInterface.dll` | Path to the vJoy DLL |
   | `[vjoy] device_id` | `1` | vJoy device number |
   | `[vjoy] axis` | `Rz` | vJoy axis to drive. Enable the same axis in Configure vJoy. |
   | `[joystick] name` | `Attack 3` | Part of your joystick's name |
   | `[joystick] button_left` / `button_right` | `4` / `5` | Button numbers as printed on the stick |
   | `[rudder] max_deflection` | `0.70` | How far the rudder moves (0 to 1 of full travel) |
   | `[rudder] ramp_time` | `0.50` | Seconds to move from center to full deflection |
   | `[rudder] return_time` | `0.20` | Seconds to return to center after release |
   | `[aim] enabled` | `yes` | `no` = rudder only |
   | `[aim] axis_x` / `axis_y` | `1` / `2` | Physical stick axis numbers |
   | `[aim] vjoy_axis_x` / `vjoy_axis_y` | `X` / `Y` | vJoy axes for aim. Enable them in Configure vJoy. |
   | `[aim] smoothing` | `0.02` | Low-pass filter in seconds: smooths jitter, adds about this much lag. `0` = off |
   | `[aim] deadzone` | `0.02` | Stick movement near center that is ignored (0 to 0.5) |
   | `[aim] expo` | `0.5` | S-curve strength: 0 = linear, 1 = softest center |
   | `[aim] invert_x` / `invert_y` | `no` / `no` | Reverse an axis |

## Running

```
py rudder.py
```

Run `py rudder.py --help` to see the command-line options.

Start it before or after the game; it keeps working while the game window has focus. At startup it prints the joystick it found and the active settings. Press **Ctrl+C** to stop. All axes it drives are centered and vJoy is released when it stops.

Check that it works in **Monitor vJoy**: the Rz bar should move when you hold button 4 or 5. With `max_deflection = 0.70`, it moves between 15% and 85%, and rests at 50%. With aim on, the X and Y bars follow the stick, but move less near center.

**Tuning aim:** half stick gives about 50% output with `expo = 0`, 31% with `0.5`, and 13% with `1`. If the center still feels too fast, raise `expo`. If small movements feel dead, lower it. If X/Y jitter in Monitor vJoy while you hold the stick still, raise `smoothing` a little (for example `0.03`). If aiming feels sluggish, lower it or set it to `0`. Restart the script after you change these settings.

## Binding axes in a game (`--sweep`)

If you press button 4 or 5 while binding the rudder axis, some games bind the physical button as well as the vJoy axis. IL-2 Cliffs of Dover Blitz does this. The same can happen with aim: if you move the stick, the game may bind the physical stick axis instead of vJoy X/Y. To avoid this, bind one axis at a time:

1. Run one of:
   ```
   py rudder.py --sweep        (rudder axis, Rz)
   py rudder.py --sweep x      (aim X)
   py rudder.py --sweep y      (aim Y)
   ```
2. Within 5 seconds, click the matching axis field in the game's control settings.
3. The script moves that vJoy axis back and forth by itself for 10 seconds, so the game binds only the vJoy axis.
4. After the sweep, the script continues with normal control.

You usually need this only once per axis. For aim, also remove any game binding to the physical stick's X/Y axes, or both will move the aim. The wait and the sweep time are set in the `[sweep]` section of `configuration.ini`.

## Notes

- **Only one program can use a vJoy device at a time.** Do not run Joystick Gremlin (activated) or the vJoy Feeder on the same device. Otherwise the script stops with a "device is busy" error.
- **Settings errors:** if `configuration.ini` is missing, or a setting is missing or invalid, the script stops before it opens vJoy. The error names the setting to fix.

## License

MIT. See [LICENSE](LICENSE).
