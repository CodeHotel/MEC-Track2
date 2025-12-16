#!/usr/bin/env python3
# pwm.py
"""
@file pwm.py
@brief Motor PWM controller for PCA9685 + DRV8874 using Raspberry Pi I2C + GPIO.
@details
  - Uses PCA9685 channels to drive DRV8874 inputs (EN + PH per motor).
  - Uses a GPIO "kill" pin to control OE# (active-low enable on many PCA9685 boards).
  - Supports per-motor direction inversion.
"""

import time
import smbus
import RPi.GPIO as GPIO


class MotorPwmController:
    """
    @brief Motor controller for PCA9685 + DRV8874.
    @details Provides enable/kill control and per-motor signed speed control (-1..1).
    """

    # PCA9685 registers
    _MODE1 = 0x00
    _MODE2 = 0x01
    _PRESCALE = 0xFE
    _LED0_ON_L = 0x06

    # MODE1 bits
    _RESTART = 0x80
    _SLEEP = 0x10
    _AI = 0x20  # auto-increment

    # MODE2 bits
    _OUTDRV = 0x04  # totem-pole outputs

    def __init__(
        self,
        i2c_bus: int = 1,
        i2c_addr: int = 0x40,
        pwm_freq_hz: float = 1000.0,
        kill_pin: int = 27,
        motor_invert=None,
    ):
        """
        @brief Construct a MotorPwmController and initialize PCA9685.
        @param i2c_bus I2C bus number (typically 1 on Raspberry Pi).
        @param i2c_addr PCA9685 I2C address (default 0x40).
        @param pwm_freq_hz Target PWM frequency in Hz.
        @param kill_pin BCM GPIO pin controlling OE# (HIGH disables outputs, LOW enables).
        @param motor_invert Optional dict {motor_index: bool} to invert motor direction.
        """
        self.addr = i2c_addr
        self.bus = smbus.SMBus(i2c_bus)

        # GPIO setup
        self.kill_pin = kill_pin
        GPIO.setmode(GPIO.BCM)
        GPIO.setup(self.kill_pin, GPIO.OUT)
        # Default: outputs enabled (OE# low)
        GPIO.output(self.kill_pin, GPIO.LOW)

        # Motor channel mapping: motor_index -> (EN_channel, PH_channel)
        self.motor_channels = {
            6: (0, 1),
            5: (2, 3),
            4: (4, 5),
            3: (6, 7),
            2: (8, 9),
            1: (11, 10),
        }

        # Per-motor invert flags
        self.motor_invert = {m: False for m in self.motor_channels.keys()}
        if motor_invert:
            for m, inv in motor_invert.items():
                if m in self.motor_invert:
                    self.motor_invert[m] = bool(inv)

        # Initialize PCA9685
        self._init_pca9685(pwm_freq_hz)

        # Safe state
        self.stop_all_motors()

    # -------------------------------------------------------------------------
    # Low-level helpers
    # -------------------------------------------------------------------------

    def _write_reg(self, reg: int, value: int):
        """@brief Write an 8-bit value to a PCA9685 register."""
        self.bus.write_byte_data(self.addr, reg, value & 0xFF)

    def _read_reg(self, reg: int) -> int:
        """@brief Read an 8-bit value from a PCA9685 register."""
        return self.bus.read_byte_data(self.addr, reg)

    def _set_pwm_raw(self, channel: int, on_count: int, off_count: int):
        """
        @brief Set raw PWM counts for a PCA9685 channel.
        @param channel PCA9685 channel [0..15]
        @param on_count ON tick [0..4095]
        @param off_count OFF tick [0..4095]
        """
        channel = int(channel)
        on_count = int(self._clamp(on_count, 0, 4095))
        off_count = int(self._clamp(off_count, 0, 4095))

        base = self._LED0_ON_L + 4 * channel
        self._write_reg(base + 0, on_count & 0xFF)
        self._write_reg(base + 1, (on_count >> 8) & 0x0F)
        self._write_reg(base + 2, off_count & 0xFF)
        self._write_reg(base + 3, (off_count >> 8) & 0x0F)

    def _set_pwm_duty(self, channel: int, duty: float):
        """
        @brief Set PWM duty cycle for a PCA9685 channel.
        @param channel PCA9685 channel [0..15]
        @param duty Duty cycle [0.0..1.0]
        """
        duty = self._clamp(duty, 0.0, 1.0)
        off = int(round(duty * 4095.0))
        self._set_pwm_raw(channel, 0, off)

    def _init_pca9685(self, freq_hz: float):
        """
        @brief Initialize PCA9685 and set PWM frequency.
        @param freq_hz PWM frequency in Hz (clamped to PCA9685 practical range).
        """
        old_mode1 = self._read_reg(self._MODE1)
        sleep_mode = (old_mode1 & ~self._RESTART) | self._SLEEP
        self._write_reg(self._MODE1, sleep_mode)

        freq_hz = float(freq_hz)
        freq_hz = max(24.0, min(freq_hz, 1526.0))
        osc_clock = 25_000_000.0
        prescale_val = int(round(osc_clock / (4096.0 * freq_hz) - 1.0))
        prescale_val = max(3, min(prescale_val, 255))
        self._write_reg(self._PRESCALE, prescale_val)

        self._write_reg(self._MODE1, old_mode1 & ~self._SLEEP)
        time.sleep(0.005)
        self._write_reg(self._MODE1, (old_mode1 & ~self._SLEEP) | self._AI)

        self._write_reg(self._MODE2, self._OUTDRV)

    @staticmethod
    def _clamp(x, lo, hi):
        """@brief Clamp x to [lo, hi]."""
        return hi if x > hi else lo if x < lo else x

    # -------------------------------------------------------------------------
    # Public controls
    # -------------------------------------------------------------------------

    def kill_all(self):
        """
        @brief Disable all PCA9685 outputs via OE# (kill pin HIGH).
        """
        GPIO.output(self.kill_pin, GPIO.HIGH)

    def enable_all(self):
        """
        @brief Enable all PCA9685 outputs via OE# (kill pin LOW).
        """
        GPIO.output(self.kill_pin, GPIO.LOW)

    # --- Motors --------------------------------------------------------------

    def set_motor(self, motor_index: int, value: float):
        """
        @brief Set motor speed and direction.
        @param motor_index Motor index (1..6).
        @param value Signed command in [-1.0, 1.0]. Sign = direction, magnitude = duty.
        """
        if motor_index not in self.motor_channels:
            raise ValueError(f"Invalid motor_index {motor_index}, expected 1..6")

        en_ch, ph_ch = self.motor_channels[motor_index]
        invert = self.motor_invert[motor_index]

        value = self._clamp(value, -1.0, 1.0)

        print(
            f"[set_motor] motor={motor_index} "
            f"dir={'FWD' if (value > 0) ^ invert else 'REV' if value != 0 else 'STOP'} "
            f"mag={abs(value):.3f}"
        )

        if abs(value) < 1e-4:
            self._set_pwm_duty(en_ch, 0.0)
            self._set_pwm_duty(ph_ch, 0.0)
            return

        duty = abs(value)  # no hardcap
        duty = self._clamp(duty, 0.0, 1.0)

        direction_forward = value > 0.0
        if invert:
            direction_forward = not direction_forward

        if direction_forward:
            self._set_pwm_duty(ph_ch, 1.0)
        else:
            self._set_pwm_duty(ph_ch, 0.0)

        self._set_pwm_duty(en_ch, duty)

    def stop_all_motors(self):
        """
        @brief Stop all motors by setting each EN channel to 0 duty.
        """
        for _motor_index, (en_ch, _ph_ch) in self.motor_channels.items():
            self._set_pwm_duty(en_ch, 0.0)

    # --- General -------------------------------------------------------------

    def cleanup(self):
        """
        @brief Put hardware in a safe state and release resources.
        """
        try:
            self.kill_all()
        except Exception:
            pass
        try:
            self.bus.close()
        except Exception:
            pass
        GPIO.cleanup()
