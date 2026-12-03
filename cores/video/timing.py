"""Video frame timings, as a reference for the testbenches.

A `Timing` describes a frame the way CEA-861 and the `video_timing` generics
do: each line is the visible pixels, the front porch, the sync pulse and the
back porch, and each frame is the same in lines.
"""

import os
from dataclasses import dataclass, fields, replace


@dataclass(frozen=True)
class Timing:
    """A frame's timing. The defaults are CEA-861's 640x480p (VIC 1)."""

    h_active: int = 640
    h_front_porch: int = 16
    h_sync: int = 96
    h_back_porch: int = 48
    v_active: int = 480
    v_front_porch: int = 10
    v_sync: int = 2
    v_back_porch: int = 33
    #: Whether the sync pulses are active high
    positive_sync: bool = False

    @property
    def h_total(self) -> int:
        return self.h_active + self.h_front_porch + self.h_sync + self.h_back_porch

    @property
    def v_total(self) -> int:
        return self.v_active + self.v_front_porch + self.v_sync + self.v_back_porch

    @property
    def sync_active(self) -> int:
        """The level of an active sync pulse."""
        return int(self.positive_sync)

    @classmethod
    def from_environment(cls) -> "Timing":
        """The timing the DUT was built with: the defaults, overridden by the
        `GENERIC_<name>` variables `util.run_cocotb` sets for each `-g`."""
        overrides: dict[str, int | bool] = {}
        for field in fields(cls):
            value = os.environ.get(f"GENERIC_{field.name}")
            if value is not None:
                overrides[field.name] = value.lower() == "true" if field.type is bool else int(value)
        return replace(cls(), **overrides)
