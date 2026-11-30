# Design

## Goal

Heat each room to the temperature wanted, when it is wanted, using as little
gas as possible. Run entirely inside Home Assistant, with no cloud AI.

## What "AI" means here

A small learning model per room, not a large language model. Each room is
described by two numbers that the controller learns from its own sensor
history:

| Parameter | Meaning | Unit |
|---|---|---|
| `k_heat` | how fast the radiator warms the room at full output | °C per hour |
| `k_loss` | how fast the room loses heat to outside | fraction of the indoor/outdoor difference per hour |

The model is `dT/dt = k_heat × u − k_loss × (T_room − T_outdoor)`, where `u`
(0 to 1) is how hard the radiator is heating. `u` is 0 unless the boiler is
firing and the room's TRV is open. When the ebusd flow and return
temperatures are configured, `u` is scaled by the radiator's real output
curve, `((mean water − room) / 50)^1.3`. That way a boiler that has
modulated down to a low flow temperature does not look like a weak radiator.

The parameters are fitted with recursive least squares with a forgetting
factor. That is cheap, needs no stored history, and slowly tracks changes
such as the seasons or a radiator being bled. It learns from windows of at
least 15 minutes, using the average heating input across each window,
because most room sensors report in 0.1 °C steps and a 5 minute change is
mostly rounding. Samples are dropped while a window is open, or when the temperature moves implausibly fast (sun on the
sensor, a glitch).

The first guess comes from the room details: floor area, rated radiator
output, number of windows and outside doors. The constants behind that
guess (about 0.06 kWh/K of heat capacity per m² of floor) are rough figures
for a UK masonry house. Expect the learned values to replace them within a
week or two of heating.

### What the model is used for

* **Optimum start (pre-heat).** It solves for the time needed to reach the
  comfort temperature from the current temperature at today's outdoor
  temperature, then starts that long before the schedule turns on (×1.15
  plus 10 minutes, capped at 3 hours). Starting at the last moment means
  fewer hours above eco, which saves the most.
* **Open window detection.** A contact sensor that stays open for 2 minutes,
  or a fall faster than 3 °C/h while not heating, drops the room to frost
  protection (7 °C). A sudden fall is treated as an open window for 15
  minutes.
* **Away setback.** When every occupant's Proximity distance has been over
  200 m for 15 minutes, the nearest person's travel time home is estimated
  (distance ÷ average speed, default 30 mph) less a margin (default 30
  minutes, to notice they have set off and to be warm early). Each room is
  then allowed to cool to the lowest temperature it can recover from in that
  time (÷1.15 safety), never below its eco temperature. As people get nearer
  the allowed time shrinks, so the rooms warm up on the way home. A distance
  sensor that cannot be read counts as someone at home. Phones only report
  location every few minutes, so the margin matters.
* **Rooms with several sensors.** A space heated as one zone, such as a hall
  and landing joined by an open stairwell, can have more than one
  temperature sensor. By default the room temperature is their average,
  which suits one space where warm air rises to the top; "coldest" instead
  makes sure every part reaches the target, at the cost of the warmer part
  overshooting. A sensor that cannot be read is left out. When the set of
  sensors being read changes, the combined value jumps without the room
  changing, so that run is not used for learning or open window detection.
* **Humidity (optional).** Shown as humidity and dew point, to help spot
  condensation and damp risk on cold walls. It does not change the heating:
  at normal indoor humidity (40 to 65 %) its effect on how warm a room feels
  is a few tenths of a degree, too small to act on with 0.1 °C sensors.
* **Visibility.** The learned heat-up rate, heat loss and time to reach
  comfort are exposed as sensors, so you can see which rooms are leaky or
  under-radiatored.

## v1 control path: Nest + TRVs

```
 room sensors ─┐
 TRV states  ──┤                       ┌─> TRV setpoints (+ external temp)
 contacts    ──┼─> learn ─> decide ────┤
 schedules   ──┤                       └─> Nest setpoint ─> OpenTherm ─> VR33 ─> eBUS ─> boiler
 outdoor     ──┤
 ebusd flow/return (read only) ─┘
```

The Nest stays as the only thing that fires the boiler. That is the safest
start: if Home Assistant stops, the Nest keeps working on its last setpoint.

* **Each room** gets a target (comfort, eco, pre-heat, window open or off).
  It demands heat when it is more than 0.2 °C below target, and stops once it
  is 0.1 °C above.
* **TRVs** are given the room's target. Where the TRV accepts an external
  temperature (Sonoff TRVZB does in Zigbee2MQTT), it is also given the room
  sensor's reading, so it regulates on the room and not the warm air next to
  the radiator.
* **The Nest**:
  * if only its own room needs heat, it gets that room's target;
  * if any other room needs heat, it gets its own reading plus the call
    offset (default 1 °C), which makes it fire. The Nest room's own TRV stops
    that room overheating;
  * if nothing needs heat, it gets the idle setpoint (default 15 °C).
* **Efficiency lever.** Over OpenTherm, the Nest asks for a higher flow
  temperature the further it is below its setpoint. A small call offset keeps
  the flow temperature low, so the boiler condenses more (more efficient).
  Treat this as a tuning knob: watch `sensor.ebusd_bai_flowtemp_temp`.
* **Rate limits.** The Nest is changed at most every 5 minutes (configurable)
  and only in 0.5 °C steps, because the Google Nest API is rate limited.
* **Nest set to off** at the device (for example in summer) is respected:
  the controller leaves it alone.

### Safety

* Starts in **observe-only** mode (`switch.ai_smart_thermostat_ai_control`
  off). It learns and shows what it would do, but changes nothing. Run it like
  this for a week, then compare its decisions with what actually happened.
* One failing device does not stop the loop.
* The highest setpoint ever sent to the Nest is capped (default 24 °C).
* Rooms switched off are held at frost protection, not unheated.

## Later versions

* **v2: direct boiler control over eBUS.** Remove the Nest/VR33 from the
  loop and let Home Assistant set the flow temperature through ebusd. Then the
  model can choose the lowest flow temperature that still meets every room's
  deadline, with weather compensation using the forecast. This is the biggest
  efficiency gain, but it needs care: two controllers on the bus will fight,
  and a fallback is needed if Home Assistant goes down (an ESP32-S3 running
  ESPHome could do this).
* Use the weather forecast (not just the current outdoor temperature) for
  pre-heat.
* Learn the solar gain per room (sunny rooms need less heat in the afternoon).
* Valve position control (TRVZB "valve opening degree") for finer balancing.

## Notes on the information used

Device behaviour described here (the Sonoff TRVZB external temperature input,
Nest OpenTherm behaviour, Google Nest API rate limits) is general knowledge as
of mid-2026. Check the Zigbee2MQTT device page and current Home Assistant docs
before relying on it.
