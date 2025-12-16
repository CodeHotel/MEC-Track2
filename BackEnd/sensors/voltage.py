#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
@file voltage.py
@brief Read VCC5V using an ADS1115 over I2C (stdlib + smbus2).

This module contains a minimal, independent implementation for reading a 5V rail
(VCC5V) through an ADS1115 ADC using a resistor divider.

Hardware assumptions (same as your script):
- ADS1115 I2C address: 0x48
- Measure AIN0 vs GND (single-ended)
- Divider: VCC5V -> R_TOP -> node -> R_BOT -> GND
  ADS1115 reads the node voltage, then we scale back up to VCC5V.

Default divider values:
- R_TOP = 100k
- R_BOT = 60.4k

ADS1115 config used:
- Single-shot conversion
- MUX = AIN0 vs GND
- PGA = +/- 4.096V (LSB = 125uV)
- Data rate = 128 SPS

Example:
@code
from voltage import read_vcc5v

v = read_vcc5v(i2c_bus=1)
print(f"VCC5V = {v:.3f} V")
@endcode
"""

from __future__ import annotations

import time
from typing import Optional

from smbus2 import SMBus

__all__ = ["read_vcc5v"]


ADS1115_ADDR_DEFAULT = 0x48


def _s16(x: int) -> int:
    """@brief Convert 16-bit unsigned int to signed int16."""
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


def _ads1115_read_ain0_node_v(bus: SMBus, addr: int) -> float:
    """
    @brief Read ADS1115 AIN0 vs GND in volts (node voltage at divider midpoint).

    Uses single-shot conversion with:
    - MUX=100 (AIN0-GND)
    - PGA=001 (+/-4.096V)
    - MODE=1 (single-shot)
    - DR=100 (128 SPS)
    - COMP disabled

    @param bus Open smbus2.SMBus instance.
    @param addr ADS1115 7-bit I2C address.
    @return Node voltage in volts.
    """
    # Build config word (ADS1115 datasheet format)
    config = (
        0x8000                 # OS=1 start single conversion
        | (0x4 << 12)          # MUX=100 AIN0-GND
        | (0x1 << 9)           # PGA=001 +/-4.096V
        | (0x1 << 8)           # MODE=1 single-shot
        | (0x4 << 5)           # DR=100 128 SPS
        | 0x0003               # COMP disabled (traditional "disable" bits)
    )

    # SMBus writes words little-endian; swap bytes
    bus.write_word_data(addr, 0x01, ((config & 0xFF) << 8) | (config >> 8))

    # Wait conversion time (+ a small margin)
    time.sleep(1.0 / 128.0 + 0.002)

    raw = bus.read_word_data(addr, 0x00)
    raw = ((raw & 0xFF) << 8) | (raw >> 8)  # swap back
    code = _s16(raw)

    # For PGA=+/-4.096V: LSB = 4.096 / 32768 = 125uV
    return code * 125e-6


def read_vcc5v(
    *,
    i2c_bus: int = 1,
    ads1115_addr: int = ADS1115_ADDR_DEFAULT,
    r_top_ohm: float = 100_000.0,
    r_bot_ohm: float = 60_400.0,
    bus: Optional[SMBus] = None,
) -> float:
    """
    @brief Read VCC5V (volts) via ADS1115 + resistor divider.

    The ADS1115 measures the divider midpoint (node voltage). This function scales
    the node voltage back up to the original rail voltage:

        VCC5V = V_node * (R_TOP + R_BOT) / R_BOT

    You can either let this function open/close the I2C bus automatically,
    or pass an already-open smbus2.SMBus instance via `bus`.

    @param i2c_bus Linux I2C bus number (e.g. 1 => /dev/i2c-1). Ignored if `bus` is provided.
    @param ads1115_addr ADS1115 7-bit I2C address (default 0x48).
    @param r_top_ohm Divider top resistor in ohms (VCC5V -> node).
    @param r_bot_ohm Divider bottom resistor in ohms (node -> GND).
    @param bus Optional already-open smbus2.SMBus instance.

    @return VCC5V in volts.

    @throws OSError on I2C errors.
    @throws ValueError if resistor values are invalid.
    """
    if r_bot_ohm <= 0 or r_top_ohm < 0:
        raise ValueError("Invalid divider resistors: require r_bot_ohm>0 and r_top_ohm>=0")

    div_gain = (r_top_ohm + r_bot_ohm) / r_bot_ohm

    if bus is not None:
        v_node = _ads1115_read_ain0_node_v(bus, ads1115_addr)
        return v_node * div_gain

    with SMBus(i2c_bus) as b:
        v_node = _ads1115_read_ain0_node_v(b, ads1115_addr)
        return v_node * div_gain
