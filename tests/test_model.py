"""The learning model should recover a room's real behaviour from data."""

import math
import random

from custom_components.ai_thermostat.model import RoomModel, heating_input


def simulate(true_heat, true_loss, model, steps=2000, seed=1):
    rng = random.Random(seed)
    temp, outdoor = 18.0, 5.0
    dt = 5 / 60
    for i in range(steps):
        u = 1.0 if (i // 24) % 2 == 0 else 0.0  # 2 h on, 2 h off
        outdoor = 5.0 + 4 * math.sin(i / 288 * 2 * math.pi)
        rate = true_heat * u - true_loss * (temp - outdoor)
        new_temp = temp + rate * dt + rng.gauss(0, 0.02)
        model.update(temp, new_temp, outdoor, u, dt)
        temp = new_temp


def test_learns_parameters_from_poor_first_guess():
    model = RoomModel(k_heat=0.5, k_loss=0.3)
    simulate(true_heat=2.0, true_loss=0.08, model=model)
    assert abs(model.k_heat - 2.0) < 0.3
    assert abs(model.k_loss - 0.08) < 0.02
    assert model.confidence > 0.5


def test_rejects_implausible_jumps():
    model = RoomModel(k_heat=1.0, k_loss=0.1)
    assert not model.update(20.0, 15.0, 5.0, 0.0, 5 / 60)  # -60 degC/h
    assert model.samples == 0


def test_time_to_reach_matches_simulation():
    model = RoomModel(k_heat=2.0, k_loss=0.1)
    hours = model.hours_to_reach(16.0, 20.0, 5.0)
    assert 0 < hours < 10
    assert abs(model.predict(16.0, 5.0, 1.0, hours) - 20.0) < 0.01


def test_unreachable_target_is_infinite():
    model = RoomModel(k_heat=1.0, k_loss=0.1)  # settles at outdoor + 10
    assert math.isinf(model.hours_to_reach(10.0, 20.0, 5.0))


def test_heating_input_scales_with_flow_temperature():
    assert heating_input(False, True, 60, 50, 20) == 0.0
    assert heating_input(True, False, 60, 50, 20) == 0.0
    assert heating_input(True, True, None, None, 20) == 1.0
    low = heating_input(True, True, 40, 35, 20)
    high = heating_input(True, True, 70, 60, 20)
    assert 0 < low < high <= 1.0


def test_round_trip_storage():
    model = RoomModel(k_heat=1.7, k_loss=0.09, samples=12)
    assert RoomModel.from_dict(model.as_dict()) == model


def test_first_guess_from_room_details():
    small = RoomModel.from_room_details(8, 1000)
    big = RoomModel.from_room_details(30, 1000)
    assert small.k_heat > big.k_heat
    leaky = RoomModel.from_room_details(15, 1000, windows=4, external_doors=1)
    assert leaky.k_loss > big.k_loss


def test_sample_window_waits_for_enough_time():
    from custom_components.ai_thermostat.model import SampleWindow

    model = RoomModel(k_heat=1.0, k_loss=0.1)
    window = SampleWindow()
    window.reset(18.0)
    # A quick extra run seconds later must not be learned from on its own.
    assert not window.add(model, 18.0, 1.0, 5.0, 10 / 3600)
    assert not window.add(model, 18.1, 1.0, 5.0, 5 / 60)
    assert not window.add(model, 18.2, 1.0, 5.0, 5 / 60)
    assert window.add(model, 18.4, 1.0, 5.0, 5 / 60)
    assert model.samples == 1
    assert window.start_temp == 18.4 and window.hours == 0


def test_sample_window_restarts_after_gap():
    from custom_components.ai_thermostat.model import SampleWindow

    model = RoomModel(k_heat=1.0, k_loss=0.1)
    window = SampleWindow()
    window.reset(18.0)
    assert not window.add(model, 19.0, 1.0, 5.0, 2.0)
    assert model.samples == 0 and window.start_temp == 19.0


def test_learns_through_sample_window_with_quantised_sensor():
    from custom_components.ai_thermostat.model import SampleWindow

    model = RoomModel(k_heat=0.5, k_loss=0.3)
    window = SampleWindow()
    temp, dt = 18.0, 5 / 60
    window.reset(round(temp, 1))
    for i in range(6000):
        u = 1.0 if (i // 24) % 2 == 0 else 0.0
        temp += (2.0 * u - 0.08 * (temp - 5.0)) * dt
        window.add(model, round(temp, 1), u, 5.0, dt)
    assert abs(model.k_heat - 2.0) < 0.3
    assert abs(model.k_loss - 0.08) < 0.02


def test_heat_loss_watts_cancels_unknown_capacity():
    # Room loses 40 W/K and has a 1000 W radiator; capacity 0.5 kWh/K.
    capacity_wh = 500.0
    model = RoomModel(k_heat=1000 / capacity_wh, k_loss=40 / capacity_wh)
    assert abs(model.heat_loss_w_per_k(1000) - 40) < 1e-9
