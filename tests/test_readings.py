"""Combining several room sensors into one reading."""

import pytest

from custom_components.ai_thermostat.readings import combine, dew_point, sensor_list


def test_sensor_list_accepts_old_single_id() -> None:
    assert sensor_list("sensor.hall") == ["sensor.hall"]
    assert sensor_list(["sensor.hall", "sensor.landing"]) == ["sensor.hall", "sensor.landing"]
    assert sensor_list(None) == []
    assert sensor_list([]) == []


def test_average_and_coldest() -> None:
    assert combine([19.0, 21.0], "average") == 20.0
    assert combine([19.0, 21.0], None) == 20.0
    assert combine([19.0, 21.0], "coldest") == 19.0


def test_unreadable_sensor_is_left_out() -> None:
    assert combine([None, 21.0], "average") == 21.0
    assert combine([None, None], "average") is None
    assert combine([], "coldest") is None


def test_dew_point() -> None:
    # 20 degC at 50 % is a dew point of about 9.3 degC.
    assert dew_point(20.0, 50.0) == pytest.approx(9.3, abs=0.1)
    # Saturated air: dew point equals the air temperature.
    assert dew_point(15.0, 100.0) == pytest.approx(15.0, abs=0.01)
    assert dew_point(None, 50.0) is None
    assert dew_point(20.0, 0.0) is None
