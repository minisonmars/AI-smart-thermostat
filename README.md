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
* Follows a Nest-style programme for each day of the week, and pre-heats
  each room so it reaches every warmer step on time.
* Lets rooms cool down while everyone is out, but only as far as each room
  can recover from before the nearest person could be home (uses Proximity
  distance sensors). Never below the room's eco temperature.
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
   optionally, the ebusd flow and return temperature sensors. For away mode,
   also pick each person's *distance* sensor from the Proximity integration;
   this can be added later under **Configure**.
2. On the integration's page, choose **Add room** for each room. Pick its
   temperature sensor (or several, for a space heated as one zone such as a
   hall and landing; they are averaged by default, or you can choose to
   follow the coldest) and, if it has them, its TRVs, the TRVs' external
   temperature inputs and its window and door sensors. Type a programme
   for each day the way the Nest shows it: from each time, the temperature to
   aim for, for example `06:00 22.5, 08:00 21, 17:00 22.5, 21:30 20.5`. The
   last step carries on overnight. A blank day copies the day before, so
   filling in only Monday and Saturday gives a weekday and a weekend pattern.
   (With every day blank, a schedule helper can switch between the comfort and
   eco temperatures instead.) Tick "The boiler thermostat is in this
   room" for the room the Nest is in.
3. Leave **AI control** off for a week. Watch each room's *Mode*, *Target
   temperature*, *Heat demand* and *Time to reach next target*.
4. Turn **AI control** on.

## Entities

House: `switch.…_ai_control`, `sensor.…_thermostat_setpoint`,
`sensor.…_away_recovery_time` (heating time allowed while everyone is out).

Per room: comfort and eco temperature numbers, a heating on/off switch,
and sensors for target, mode, heat demand, time to reach the next target, learned
heat-up rate, learned heat loss and model confidence. A room with more than
one temperature sensor also gets a *Room temperature* sensor showing the
combined reading. A room given humidity sensors gets a *Dew point* sensor
(and a combined *Humidity* sensor if it has more than one).

## Development

```sh
pip install -r requirements_test.txt
pytest
ruff check . && ruff format --check .
```
