#!/usr/bin/env python3
# servo.py
"""
@file servo.py
@brief Simple /sys/class/pwm servo helper (DS3225MG or similar).
@details
  Exposes a single public function: set_angle(angle_deg).
  Uses Linux PWM sysfs to set a 50Hz signal and maps angle to pulse width.

  Notes:
  - Default mapping: 500–2500us over 270 degrees.
  - Uses any available pwmchip; prefers pwm1 if chip has >=2 channels.
"""

import os
import glob

# 20ms period = 50Hz
PERIOD_NS = 20_000_000

# DS3225MG commonly: 500–2500us over ~270° (adjust if needed)
MIN_US = 500
MAX_US = 2500
RANGE_DEG = 270.0


def _w(path: str, value) -> None:
    """@brief Write a value to a sysfs file."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(str(value))


def _pick_pwm():
    """@brief Pick a pwmchip and a channel (prefer pwm1 if available)."""
    chips = sorted(glob.glob("/sys/class/pwm/pwmchip*"))
    if not chips:
        raise RuntimeError("No /sys/class/pwm/pwmchip* found (PWM overlay loaded?)")

    for chip in chips:
        try:
            with open(os.path.join(chip, "npwm"), "r", encoding="utf-8") as f:
                npwm = int(f.read().strip())
        except Exception:
            continue
        ch = 1 if npwm >= 2 else 0
        return chip, ch

    raise RuntimeError("No usable pwmchip found")


def _ensure_exported(chip: str, ch: int) -> str:
    """@brief Ensure pwm channel is exported; returns channel directory path."""
    chdir = os.path.join(chip, f"pwm{ch}")
    if not os.path.isdir(chdir):
        try:
            _w(os.path.join(chip, "export"), ch)
        except OSError:
            # Could already be exported or permission issue; re-check below
            pass

    if not os.path.isdir(chdir):
        raise RuntimeError(f"Export failed: {chdir}")

    return chdir


def _angle_to_us(angle_deg: float) -> int:
    """@brief Convert an angle in degrees to pulse width in microseconds."""
    a = max(0.0, min(RANGE_DEG, float(angle_deg)))
    us = MIN_US + (MAX_US - MIN_US) * (a / RANGE_DEG)
    return int(round(us))


def set_angle(angle_deg: float) -> None:
    """
    @brief Set servo angle (writes PWM period + duty cycle and enables output).
    @param angle_deg Target angle in degrees (clamped to 0..RANGE_DEG).
    @raises RuntimeError if PWM sysfs nodes cannot be found/used.

    @note This function does not sleep; caller can decide if/when to delay.
    """
    chip, ch = _pick_pwm()
    chdir = _ensure_exported(chip, ch)

    enable_path = os.path.join(chdir, "enable")
    period_path = os.path.join(chdir, "period")
    duty_path = os.path.join(chdir, "duty_cycle")

    # Disable first (best-effort), then configure, then enable
    try:
        _w(enable_path, 0)
    except OSError:
        pass

    _w(period_path, PERIOD_NS)
    _w(duty_path, _angle_to_us(angle_deg) * 1000)  # us -> ns
    _w(enable_path, 1)
