"""Turn a room's sensors into one temperature (and humidity) reading.

A room can have more than one temperature sensor, for example a hall and
landing heated as one zone up an open stairwell. The readings are combined
into one room temperature:

* ``average`` (the default): the mean of the sensors that can be read. Best
  for one space where warm air rises, so the top reads warmer than the bottom
  but both are the same room.
* ``coldest``: the lowest reading. Makes sure every part of the room reaches
  the target, at the cost of the warmest part overshooting.

A sensor that cannot be read is left out; only when none can be read is the
room temperature unknown.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from .const import COMBINE_COLDEST


def sensor_list(value: str | Sequence[str] | None) -> list[str]:
    """The configured sensors as a list (older rooms stored a single id)."""
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [v for v in value if v]


def combine(values: Iterable[float | None], method: str | None) -> float | None:
    """One reading from several, ignoring the ones that could not be read."""
    readings = [v for v in values if v is not None]
    if not readings:
        return None
    if method == COMBINE_COLDEST:
        return min(readings)
    return sum(readings) / len(readings)


def dew_point(temperature: float | None, humidity: float | None) -> float | None:
    """Dew point in °C from air temperature (°C) and relative humidity (%).

    Magnus formula with the Alduchov and Eskridge constants; good to about
    0.1 °C over normal indoor conditions.
    """
    if temperature is None or humidity is None or not 0 < humidity <= 100:
        return None
    b, c = 17.625, 243.04
    gamma = math.log(humidity / 100) + b * temperature / (c + temperature)
    return c * gamma / (b - gamma)
