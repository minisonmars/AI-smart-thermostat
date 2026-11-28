# AI Smart Thermostat

A Home Assistant integration that learns how each room in your house heats up
and cools down, and uses that to heat every room just in time, at the lowest
temperature it can.

The "AI" is a small learning model that runs locally inside Home Assistant.
There is no cloud service and no language model. See
[docs/design.md](docs/design.md) for how it works.

**Status: v1, early.** It works through your existing Nest (or any Home
Assistant `climate` thermostat that fires the boiler) and your TRVs.

## What it does

* Learns each room's heat-up rate and heat loss from its own sensors.
* Pre-heats each room so it reaches comfort just as its schedule starts.
* Drops a room to frost protection when a window or door is left open.
* Sets your TRVs, and passes them the room temperature if they accept one
  (Sonoff TRVZB does).
* Tells the Nest when to fire the boiler, using a small offset so the boiler
  runs at a lower, more efficient flow temperature.
* Starts in **observe-only** mode, so you can check its decisions before it
  changes anything.

## Install

The easiest way is the Home Assistant Marketplace (formerly
[HACS](https://hacs.xyz)): ⋮ → Custom repositories → add
`https://github.com/minisonmars/AI-smart-thermostat` as an **Integration**,
then download "AI Smart Thermostat".

Without the Marketplace, use the **Terminal & SSH** add-on (it works in a
phone browser):

```sh
cd /config
git clone https://github.com/minisonmars/AI-smart-thermostat ai-smart-thermostat
mkdir -p custom_components
cp -r ai-smart-thermostat/custom_components/ai_thermostat custom_components/
```

To update later, run `git -C /config/ai-smart-thermostat pull` and copy the
folder again.

Then restart Home Assistant.

## Set up

1. **Settings → Devices & services → Add integration → AI Smart Thermostat.**
   Pick the Nest, an outdoor temperature (sensor or weather entity) and,
   optionally, the ebusd flow and return temperature sensors.
2. On the integration's page, choose **Add room** for each room. Pick its
   temperature sensor and, if it has them, its TRVs, the TRVs' external
   temperature inputs and its window and door sensors. Type the times you
   want it warm, for example `06:30-08:00, 17:00-22:00` for weekdays and
   `08:00-22:00` for weekends; it pre-heats so the room is warm by the start
   time. (A Home Assistant schedule helper can be picked instead.) Tick "The boiler thermostat is in this
   room" for the room the Nest is in.
3. Leave **AI control** off for a week. Watch each room's *Mode*, *Target
   temperature*, *Heat demand* and *Time to reach comfort*.
4. Turn **AI control** on.

## Entities

House: `switch.…_ai_control`, `sensor.…_thermostat_setpoint`.

Per room: comfort and eco temperature numbers, a heating on/off switch,
and sensors for target, mode, heat demand, time to reach comfort, learned
heat-up rate, learned heat loss and model confidence.

## Development

```sh
pip install -r requirements_test.txt
pytest
ruff check . && ruff format --check .
```
