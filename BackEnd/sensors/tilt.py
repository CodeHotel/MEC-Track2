#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
@file tilt.py
@brief Read BMI270 pitch/roll using Linux i2c-dev (stdlib only; ioctl I2C_RDWR).

@details
This module exposes a single high-level API, read_angle(), that reads the
accelerometer from a Bosch BMI270 IMU over Linux /dev/i2c-* (i2c-dev) and
returns (pitch_deg, roll_deg) in degrees.

Key features:
- Standard library only (no smbus / periphery / numpy).
- Uses Linux i2c-dev I2C_RDWR ioctl (combined write+read transactions).
- One-time BMI270 initialization + config load (Bosch config file, 8192 bytes).
- One-time "still = 0°" calibration on the first read_angle() call.
- Pitch/Roll sign conventions match the original experiment:
  - Pitch: nose-up => positive; nose-down => negative
  - Roll:  CCW/left tilt => positive; CW/right tilt => negative

Tilt math (accelerometer-only):
- pitch = atan2(ax_g, az_g)
- roll  = atan2(-ay_g, az_g)

Important notes:
- Accelerometer-only tilt is accurate at rest / constant-velocity motion.
  During aggressive maneuvers (linear acceleration), gravity is not the only
  acceleration component, so pitch/roll will be biased.
- Requires a valid Bosch BMI270 config file of exactly 8192 bytes.
- Typically requires root or appropriate permissions to open /dev/i2c-*.

Typical usage:
@code{.py}
from tilt import read_angle, close

try:
    while True:
        pitch, roll = read_angle(cfg_path="./bmi270_config_file.bin")
        print(pitch, roll)
finally:
    close()
@endcode
"""

from __future__ import annotations

import os
import time
import math
import ctypes
import fcntl
from dataclasses import dataclass
from typing import Optional, Tuple

__all__ = ["read_angle", "close", "reset", "is_initialized"]

# ---- Linux i2c-dev ioctl constants ----
I2C_RDWR = 0x0707
I2C_M_RD = 0x0001


class i2c_msg(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint16),
        ("flags", ctypes.c_uint16),
        ("len", ctypes.c_uint16),
        ("buf", ctypes.c_void_p),
    ]


class i2c_rdwr_ioctl_data(ctypes.Structure):
    _fields_ = [
        ("msgs", ctypes.c_void_p),
        ("nmsgs", ctypes.c_uint32),
    ]


def _i2c_write(fd: int, addr: int, payload: bytes) -> None:
    """@internal Perform a single I2C write transaction using I2C_RDWR."""
    buf = ctypes.create_string_buffer(payload)
    msg = i2c_msg(addr=addr, flags=0, len=len(payload), buf=ctypes.cast(buf, ctypes.c_void_p))
    msgs = (i2c_msg * 1)(msg)
    data = i2c_rdwr_ioctl_data(msgs=ctypes.cast(msgs, ctypes.c_void_p), nmsgs=1)
    fcntl.ioctl(fd, I2C_RDWR, data)


def _i2c_read(fd: int, addr: int, reg: int, n: int) -> bytes:
    """
    @internal Perform a register read using a combined write(reg) + read(n) via I2C_RDWR.
    @param fd Open file descriptor for /dev/i2c-*.
    @param addr 7-bit I2C slave address.
    @param reg Register address to read.
    @param n Number of bytes to read.
    @return Raw bytes read from the device.
    """
    reg_buf = ctypes.create_string_buffer(bytes([reg & 0xFF]))
    rd_buf = ctypes.create_string_buffer(n)

    msg_w = i2c_msg(addr=addr, flags=0, len=1, buf=ctypes.cast(reg_buf, ctypes.c_void_p))
    msg_r = i2c_msg(addr=addr, flags=I2C_M_RD, len=n, buf=ctypes.cast(rd_buf, ctypes.c_void_p))

    msgs = (i2c_msg * 2)(msg_w, msg_r)
    data = i2c_rdwr_ioctl_data(msgs=ctypes.cast(msgs, ctypes.c_void_p), nmsgs=2)
    fcntl.ioctl(fd, I2C_RDWR, data)
    return rd_buf.raw


def _write_reg(fd: int, addr: int, reg: int, val: int) -> None:
    """@internal Write a single 8-bit value to a device register."""
    _i2c_write(fd, addr, bytes([reg & 0xFF, val & 0xFF]))


def _write_reg_burst(fd: int, addr: int, reg: int, data_bytes: bytes) -> None:
    """@internal Burst write starting at a register address."""
    _i2c_write(fd, addr, bytes([reg & 0xFF]) + data_bytes)


def _read_reg(fd: int, addr: int, reg: int) -> int:
    """@internal Read a single 8-bit register."""
    return _i2c_read(fd, addr, reg, 1)[0]


def _int16_le(lo: int, hi: int) -> int:
    """@internal Convert little-endian (lo, hi) bytes to signed int16."""
    v = ((hi & 0xFF) << 8) | (lo & 0xFF)
    if v & 0x8000:
        v -= 0x10000
    return v


def _load_config_file(path: str) -> bytes:
    """
    @internal Load the Bosch BMI270 config blob.
    @param path Path to config file.
    @return Config bytes (must be 8192 bytes).
    @throws FileNotFoundError If the file does not exist.
    @throws ValueError If the file is not exactly 8192 bytes.
    """
    with open(path, "rb") as f:
        cfg = f.read()
    if len(cfg) != 8192:
        raise ValueError(f"BMI270 config file must be exactly 8192 bytes, got {len(cfg)}")
    return cfg


def _bmi270_init(fd: int, addr: int, cfg_path: str) -> None:
    """
    @internal Initialize BMI270 by loading the Bosch config file and verifying status.
    @param fd Open file descriptor for /dev/i2c-*.
    @param addr 7-bit I2C slave address.
    @param cfg_path Path to the 8192-byte Bosch config file.
    @throws ValueError If cfg file size is incorrect.
    @throws RuntimeError If INTERNAL_STATUS does not report init_ok.
    """
    # 1) Disable advanced power save: PWR_CONF (0x7C) = 0x00
    _write_reg(fd, addr, 0x7C, 0x00)
    time.sleep(0.001)  # >=450us

    # 2) Prepare config load: INIT_CTRL (0x59) = 0x00
    _write_reg(fd, addr, 0x59, 0x00)

    # 3) Load config file into INIT_DATA (0x5E)
    cfg = _load_config_file(cfg_path)
    CHUNK = 32

    for off in range(0, len(cfg), CHUNK):
        chunk = cfg[off : off + CHUNK]
        base = off // 2  # base address increments by 2 bytes in this scheme

        _write_reg(fd, addr, 0x5B, base & 0x0F)         # INIT_ADDR_0
        _write_reg(fd, addr, 0x5C, (base >> 4) & 0xFF)  # INIT_ADDR_1
        _write_reg_burst(fd, addr, 0x5E, chunk)         # INIT_DATA burst

    # 4) Complete config load: INIT_CTRL (0x59) = 0x01
    _write_reg(fd, addr, 0x59, 0x01)

    # 5) Wait >=20ms then check INTERNAL_STATUS (0x21) message == 0x01 (init_ok)
    time.sleep(0.03)
    ist = _read_reg(fd, addr, 0x21)
    msg = ist & 0x0F
    if msg != 0x01:
        raise RuntimeError(f"BMI270 init failed: INTERNAL_STATUS=0x{ist:02X} (message=0x{msg:X})")


def _bmi270_config_sensors(fd: int, addr: int) -> float:
    """
    @internal Configure accelerometer/gyroscope and enable power.
    @param fd Open file descriptor for /dev/i2c-*.
    @param addr 7-bit I2C slave address.
    @return Accelerometer scale factor in LSB per g (used to convert counts->g).
    """
    # ACC_RANGE (0x41): ±4g => 8192 LSB/g (per your original script)
    _write_reg(fd, addr, 0x41, 0x01)
    _write_reg(fd, addr, 0x40, 0xA8)  # ACC_CONF (100 Hz-ish)

    # GYR_RANGE (0x43): ±500 dps (kept enabled; not required for accel tilt)
    _write_reg(fd, addr, 0x43, 0x02)
    _write_reg(fd, addr, 0x42, 0xA8)  # GYR_CONF (100 Hz-ish)

    # Enable accel + gyro: PWR_CTRL (0x7D) => 0x06
    _write_reg(fd, addr, 0x7D, 0x06)

    return 8192.0


def _read_accel_counts(fd: int, addr: int) -> Tuple[int, int, int]:
    """
    @internal Read raw accelerometer counts from BMI270.
    @param fd Open file descriptor for /dev/i2c-*.
    @param addr 7-bit I2C slave address.
    @return (ax, ay, az) signed int16 counts.
    """
    d = _i2c_read(fd, addr, 0x0C, 6)
    ax = _int16_le(d[0], d[1])
    ay = _int16_le(d[2], d[3])
    az = _int16_le(d[4], d[5])
    return ax, ay, az


def _tilt_from_accel_g(ax_g: float, ay_g: float, az_g: float) -> Tuple[float, float]:
    """
    @internal Compute pitch/roll from acceleration in g.
    @param ax_g Acceleration along X in g.
    @param ay_g Acceleration along Y in g.
    @param az_g Acceleration along Z in g.
    @return (pitch_deg, roll_deg) in degrees.

    @note Sign conventions match experimental behavior:
          - Pitch up => ax_g positive => pitch positive
          - Roll left/CCW => ay_g negative => roll positive (use -ay_g)
    """
    pitch = math.degrees(math.atan2(ax_g, az_g))
    roll = math.degrees(math.atan2(-ay_g, az_g))
    return pitch, roll


@dataclass
class _Context:
    """@internal Holds persistent device handle and calibration offsets."""
    fd: int
    addr: int
    acc_lsb_per_g: float
    pitch0: float
    roll0: float


_ctx: Optional[_Context] = None


def is_initialized() -> bool:
    """
    @brief Check whether the module has already opened and initialized the BMI270.
    @return True if initialized, False otherwise.
    """
    return _ctx is not None


def reset() -> None:
    """
    @brief Reset module state and close any open I2C file descriptor.

    After calling reset(), the next read_angle() call will re-open /dev/i2c-*
    and perform initialization + calibration again.

    @note This is equivalent to calling close().
    """
    close()


def close() -> None:
    """
    @brief Close any open I2C device handle and clear internal module state.
    """
    global _ctx
    if _ctx is not None:
        try:
            os.close(_ctx.fd)
        finally:
            _ctx = None


def _ensure_initialized(dev: str, addr: int, cfg_path: str, calib_samples: int, calib_delay_s: float) -> _Context:
    """
    @internal Ensure the device is opened, initialized, configured, and calibrated once.
    @param dev Path to /dev/i2c-* node (e.g. "/dev/i2c-1").
    @param addr 7-bit I2C slave address.
    @param cfg_path Path to 8192-byte Bosch config file.
    @param calib_samples Number of samples to average for initial zeroing.
    @param calib_delay_s Delay between calibration samples (seconds).
    @return Initialized context object.
    @throws OSError If opening or ioctl calls fail.
    @throws RuntimeError If CHIP_ID mismatch or init status indicates failure.
    @throws FileNotFoundError / ValueError For missing/invalid config file.
    """
    global _ctx
    if _ctx is not None:
        return _ctx

    fd = os.open(dev, os.O_RDWR)

    try:
        chip_id = _read_reg(fd, addr, 0x00)
        if chip_id != 0x24:
            raise RuntimeError(f"Unexpected CHIP_ID 0x{chip_id:02X} (expected 0x24)")

        _bmi270_init(fd, addr, cfg_path)
        acc_lsb_per_g = _bmi270_config_sensors(fd, addr)

        # --- calibration: "still = 0°" ---
        n = max(1, int(calib_samples))
        sx = sy = sz = 0.0
        for _ in range(n):
            ax, ay, az = _read_accel_counts(fd, addr)
            sx += ax / acc_lsb_per_g
            sy += ay / acc_lsb_per_g
            sz += az / acc_lsb_per_g
            if calib_delay_s > 0:
                time.sleep(calib_delay_s)

        ax0, ay0, az0 = sx / n, sy / n, sz / n
        pitch0, roll0 = _tilt_from_accel_g(ax0, ay0, az0)

        _ctx = _Context(fd=fd, addr=addr, acc_lsb_per_g=acc_lsb_per_g, pitch0=pitch0, roll0=roll0)
        return _ctx

    except Exception:
        # If anything fails, ensure fd isn't leaked.
        try:
            os.close(fd)
        except Exception:
            pass
        raise


def read_angle(
    dev: str = "/dev/i2c-1",
    addr: int = 0x68,
    cfg_path: str = "./bmi270_config_file.bin",
    calib_samples: int = 50,
    calib_delay_s: float = 0.01,
) -> Tuple[float, float]:
    """
    @brief Read pitch/roll angles (degrees) from BMI270 over I2C.

    @details
    On the first call, this function:
    - opens the I2C device node (dev),
    - loads and applies the BMI270 config file (cfg_path),
    - enables accel/gyro,
    - performs a short calibration so that "still" becomes (0°, 0°).

    On subsequent calls, it:
    - reads the accelerometer once,
    - computes pitch/roll (deg),
    - subtracts the stored zero offsets,
    - returns (pitch_deg, roll_deg).

    Sign conventions:
    - Pitch: nose-up positive; nose-down negative
    - Roll:  CCW/left positive; CW/right negative

    @param dev Path to Linux I2C device node (e.g. "/dev/i2c-1").
    @param addr 7-bit I2C address of BMI270 (default 0x68).
    @param cfg_path Path to BMI270 config file (must be exactly 8192 bytes).
    @param calib_samples Number of samples to average for zeroing on first call.
    @param calib_delay_s Delay between calibration samples (seconds).
    @return (pitch_deg, roll_deg) as floats.

    @throws OSError If I2C device cannot be opened or ioctl fails.
    @throws FileNotFoundError / ValueError If cfg_path missing or wrong size.
    @throws RuntimeError If CHIP_ID mismatch or init status indicates failure.
    """
    ctx = _ensure_initialized(dev, addr, cfg_path, calib_samples, calib_delay_s)

    ax, ay, az = _read_accel_counts(ctx.fd, ctx.addr)

    ax_g = ax / ctx.acc_lsb_per_g
    ay_g = ay / ctx.acc_lsb_per_g
    az_g = az / ctx.acc_lsb_per_g

    pitch, roll = _tilt_from_accel_g(ax_g, ay_g, az_g)

    pitch -= ctx.pitch0
    roll -= ctx.roll0

    return pitch, roll
