"""Per-room thermal model that learns online.

This is the "AI" in the project: a small grey-box model of each room,
fitted continuously from the room's own temperature history.

    dT/dt = k_heat * u  -  k_loss * (T_room - T_out)

    T_room  room temperature (degC)
    T_out   outdoor temperature (degC)
    u       heating input, 0..1 (see ``heating_input``)
    k_heat  degC per hour the room gains at full heating input
    k_loss  fraction of the indoor/outdoor difference lost per hour (1/h)

The two parameters are learned with recursive least squares (RLS) with a
forgetting factor, so the model tracks slow changes (seasons, new curtains,
a radiator being bled) without storing any history.

This module has no Home Assistant imports so it can be unit tested on its own.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# Bounds keep the learned values physically sensible even with noisy data.
K_HEAT_MIN, K_HEAT_MAX = 0.05, 15.0  # degC/h
K_LOSS_MIN, K_LOSS_MAX = 0.005, 1.0  # 1/h

# Radiator output follows roughly (mean water temp - room temp) ^ 1.3,
# rated at a 50 K difference (EN 442). Used to scale the heating input.
RADIATOR_EXPONENT = 1.3
RATED_DELTA_T = 50.0

# Starting guess for effective heat capacity per m2 of floor (kWh/K).
# This is a rough figure for a UK masonry house; the learner replaces it.
CAPACITY_KWH_PER_K_PER_M2 = 0.06
DEFAULT_K_LOSS = 0.06


def heating_input(
    firing: bool,
    valve_open: bool,
    flow_temp: float | None,
    return_temp: float | None,
    room_temp: float,
) -> float:
    """Return u in 0..1: how hard the radiator is heating the room.

    Without boiler temperatures this is simply on/off. With eBUS flow and
    return temperatures it is scaled by the radiator's real output curve, so
    the model is not confused when the boiler modulates down to a low flow
    temperature.
    """
    if not (firing and valve_open):
        return 0.0
    if flow_temp is None:
        return 1.0
    mean_water = flow_temp if return_temp is None else (flow_temp + return_temp) / 2
    delta = max(0.0, mean_water - room_temp)
    return min(1.0, (delta / RATED_DELTA_T) ** RADIATOR_EXPONENT)


@dataclass
class RoomModel:
    """Learned thermal parameters for one room."""

    k_heat: float
    k_loss: float
    # RLS covariance, row major 2x2. Large = uncertain.
    p: list[float] = field(default_factory=lambda: [10.0, 0.0, 0.0, 0.1])
    samples: int = 0
    forgetting: float = 0.998

    @classmethod
    def from_room_details(
        cls,
        floor_area_m2: float | None,
        radiator_watts: float | None,
        windows: int = 0,
        external_doors: int = 0,
    ) -> RoomModel:
        """Build a first guess from room size, radiators and openings."""
        k_heat = 1.5
        if floor_area_m2 and radiator_watts:
            capacity = max(0.2, floor_area_m2 * CAPACITY_KWH_PER_K_PER_M2)
            # u=1 means the radiator's rated (dT50) output, so k_heat is the
            # rated output divided by the room's heat capacity.
            k_heat = (radiator_watts / 1000.0) / capacity
        # More glazing and outside doors lose heat faster. Rough nudges only.
        k_loss = DEFAULT_K_LOSS + 0.01 * windows + 0.015 * external_doors
        return cls(
            k_heat=_clamp(k_heat, K_HEAT_MIN, K_HEAT_MAX),
            k_loss=_clamp(k_loss, K_LOSS_MIN, K_LOSS_MAX),
        )

    # ------------------------------------------------------------------ learn

    def update(
        self,
        temp_start: float,
        temp_end: float,
        outdoor: float,
        u: float,
        hours: float,
    ) -> bool:
        """Learn from one interval. Returns False if the sample was rejected."""
        if hours <= 0 or hours > 1.0:
            return False
        rate = (temp_end - temp_start) / hours
        # A room cannot really change faster than this; it is a door, a
        # window, the sun on the sensor or a sensor glitch.
        if abs(rate) > 6.0:
            return False
        mean_temp = (temp_start + temp_end) / 2
        x0, x1 = u, -(mean_temp - outdoor)
        if abs(x0) < 1e-6 and abs(x1) < 0.5:
            return False  # nothing to learn from

        p00, p01, p10, p11 = self.p
        lam = self.forgetting
        px0 = p00 * x0 + p01 * x1
        px1 = p10 * x0 + p11 * x1
        denom = lam + x0 * px0 + x1 * px1
        g0, g1 = px0 / denom, px1 / denom
        err = rate - (self.k_heat * x0 + self.k_loss * x1)

        self.k_heat = _clamp(self.k_heat + g0 * err, K_HEAT_MIN, K_HEAT_MAX)
        self.k_loss = _clamp(self.k_loss + g1 * err, K_LOSS_MIN, K_LOSS_MAX)

        # P = (P - g x^T P) / lambda
        xp0 = x0 * p00 + x1 * p10
        xp1 = x0 * p01 + x1 * p11
        new_p = [
            (p00 - g0 * xp0) / lam,
            (p01 - g0 * xp1) / lam,
            (p10 - g1 * xp0) / lam,
            (p11 - g1 * xp1) / lam,
        ]
        # Stop the covariance blowing up during long idle spells.
        self.p = [_clamp(v, -100.0, 100.0) for v in new_p]
        self.samples += 1
        return True

    # ---------------------------------------------------------------- predict

    def equilibrium(self, outdoor: float, u: float = 1.0) -> float:
        """Temperature the room settles at with constant heating input u."""
        return outdoor + self.k_heat * u / self.k_loss

    def hours_to_reach(
        self, current: float, target: float, outdoor: float, u: float = 1.0
    ) -> float:
        """Hours of heating needed to go from current to target.

        Returns 0 if already there and ``math.inf`` if the target cannot be
        reached with this heating input.
        """
        if current >= target:
            return 0.0
        t_eq = self.equilibrium(outdoor, u)
        if t_eq <= target + 0.05:
            return math.inf
        return -math.log((target - t_eq) / (current - t_eq)) / self.k_loss

    def lowest_start(self, target: float, outdoor: float, u: float, hours: float) -> float:
        """Lowest temperature from which ``target`` can be reached in ``hours``."""
        t_eq = self.equilibrium(outdoor, u)
        if hours <= 0 or t_eq <= target + 0.05:
            return target
        return t_eq + (target - t_eq) * math.exp(self.k_loss * hours)

    def predict(self, current: float, outdoor: float, u: float, hours: float) -> float:
        """Room temperature after ``hours`` with constant input u."""
        t_eq = self.equilibrium(outdoor, u)
        return t_eq + (current - t_eq) * math.exp(-self.k_loss * hours)

    def heat_loss_w_per_k(self, radiator_watts: float) -> float:
        """Room heat loss in W per degC of indoor/outdoor difference.

        k_heat is rated radiator output / heat capacity and k_loss is heat
        loss / heat capacity, so their ratio cancels the (unknown) heat
        capacity: loss = rated output x k_loss / k_heat.
        """
        return radiator_watts * self.k_loss / self.k_heat

    @property
    def confidence(self) -> float:
        """0..1, rises as samples accumulate and uncertainty shrinks."""
        uncertainty = abs(self.p[0]) / 10.0
        by_samples = min(1.0, self.samples / 500.0)
        return _clamp(by_samples * (1.0 - min(1.0, uncertainty)), 0.0, 1.0)

    # ----------------------------------------------------------- persistence

    def as_dict(self) -> dict:
        return {
            "k_heat": self.k_heat,
            "k_loss": self.k_loss,
            "p": list(self.p),
            "samples": self.samples,
        }

    @classmethod
    def from_dict(cls, data: dict) -> RoomModel:
        return cls(
            k_heat=float(data["k_heat"]),
            k_loss=float(data["k_loss"]),
            p=[float(v) for v in data.get("p", [10.0, 0.0, 0.0, 0.1])],
            samples=int(data.get("samples", 0)),
        )


@dataclass
class SampleWindow:
    """Collects readings until there is enough time to learn from.

    Room sensors usually report in 0.1 degC steps, so a 5 minute change is
    mostly rounding noise. Learning from 15+ minute windows, using the average
    heating input across the window, gives much cleaner rates. Short, extra
    runs (e.g. after a button press) simply add to the current window.
    """

    min_hours: float = 0.25
    max_hours: float = 1.0
    start_temp: float | None = None
    hours: float = 0.0
    u_hours: float = 0.0
    outdoor_hours: float = 0.0

    def reset(self, temp: float | None) -> None:
        self.start_temp = temp
        self.hours = self.u_hours = self.outdoor_hours = 0.0

    def add(
        self, model: RoomModel, temp: float | None, u: float, outdoor: float, hours: float
    ) -> bool:
        """Add an interval during which input u was applied. Returns True if learned."""
        if temp is None or self.start_temp is None or hours <= 0:
            self.reset(temp)
            return False
        self.hours += hours
        self.u_hours += u * hours
        self.outdoor_hours += outdoor * hours
        if self.hours > self.max_hours:
            self.reset(temp)  # a gap in readings: start again
            return False
        if self.hours < self.min_hours:
            return False
        learned = model.update(
            self.start_temp,
            temp,
            self.outdoor_hours / self.hours,
            self.u_hours / self.hours,
            self.hours,
        )
        self.reset(temp)
        return learned


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
