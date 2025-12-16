"""
Pure data-structure module for vehicle I/O.

Notes:
- "readonly" / "writable" are *notations only* and are represented as regular fields.
- Float ranges are validated on assignment (best-effort). Disable by setting `validate=False`.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from enum import Enum
from math import isnan
from typing import Any, Dict, Tuple


class Gear(Enum):
    MAIN = "main"
    AUX = "aux"
    SUBMERGE = "submerge"


class Buoyancy(Enum):
    RISE = "rise"
    FALL = "fall"
    STILL = "still"


Range = Tuple[float, float]


def _validate_float_range(name: str, value: float, r: Range) -> None:
    lo, hi = r
    if not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a float-like number, got {type(value).__name__}")
    value = float(value)
    if isnan(value):
        raise ValueError(f"{name} cannot be NaN")
    if value < lo or value > hi:
        raise ValueError(f"{name} must be in range [{lo}, {hi}], got {value}")


@dataclass(slots=True)
class VehicleData:
    """
    Combined command + telemetry data.

    Ranges:
      - *Limit fields:  [0.0 .. 1.0]
      - *Drive fields:  [-1.0 .. 1.0]
      - *Duty fields:   [-1.0 .. 1.0]
      - Pitch/Roll:     [-180 .. 180]
      - Voltage:        [0 .. 100]
    """

    # -----------------
    # writable (notation)
    # -----------------
    gear: Gear = Gear.MAIN

    motor_limit: float = field(default=1.0, metadata={"range": (0.0, 1.0)})
    left_motor_drive: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})
    right_motor_drive: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})

    buoyancy: Buoyancy = Buoyancy.STILL

    propeller_limit: float = field(default=1.0, metadata={"range": (0.0, 1.0)})
    left_propeller_drive: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})
    right_propeller_drive: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})

    client_speaking: bool = False

    # -----------------
    # readonly (notation)
    # -----------------
    left_motor_duty: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})
    right_motor_duty: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})

    left_propeller_duty: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})
    right_propeller_duty: float = field(default=0.0, metadata={"range": (-1.0, 1.0)})

    pitch: float = field(default=0.0, metadata={"range": (-180.0, 180.0)})
    roll: float = field(default=0.0, metadata={"range": (-180.0, 180.0)})

    voltage: float = field(default=0.0, metadata={"range": (0.0, 100.0)})

    # Internal toggle: keep validation but allow users to disable it if desired
    validate: bool = True

    # Cache for fast lookups: field -> range
    _ranges: Dict[str, Range] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._ranges = {}
        for f in fields(self):
            r = f.metadata.get("range")
            if r is not None:
                self._ranges[f.name] = r

        if self.validate:
            for name, r in self._ranges.items():
                _validate_float_range(name, getattr(self, name), r)

    def __setattr__(self, name: str, value: Any) -> None:
        # Assign first (slots-safe)
        object.__setattr__(self, name, value)

        # Best-effort validation after assignment
        if name in ("validate", "_ranges"):
            return
        try:
            validate = object.__getattribute__(self, "validate")
            ranges = object.__getattribute__(self, "_ranges")
        except Exception:
            return

        if validate and isinstance(ranges, dict) and name in ranges:
            _validate_float_range(name, float(value), ranges[name])


__all__ = [
    "Gear",
    "Buoyancy",
    "VehicleData",
]
