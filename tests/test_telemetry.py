import pytest

from conftest import bad_trip_rows, write_trip
from telemetry import downsample, evaluate_checks, read_trip, trip_facts


def by_key(checks):
    return {c["key"]: c for c in checks}


def test_bad_trip_raises_fuel_trim_and_coolant_flags(bad_trip, config):
    _, columns = read_trip(bad_trip)
    checks = by_key(evaluate_checks(config, columns))
    assert checks["ltft"]["status"] == "flag"
    assert checks["ltft"]["value"] == pytest.approx(10.0)
    assert checks["coolant"]["status"] == "flag"
    assert checks["coolant"]["value"] == 101.0


def test_voltage_ignores_engine_off_rows(bad_trip, config):
    # 12.3 V with the engine off must not count as a charging problem.
    _, columns = read_trip(bad_trip)
    voltage = by_key(evaluate_checks(config, columns))["voltage"]
    assert voltage["status"] == "ok"
    assert voltage["value"] == pytest.approx(14.1)


def test_low_charging_voltage_is_flagged(tmp_path, config):
    rows = [{"RPM": 2000.0, "CONTROL_MODULE_VOLTAGE": 12.6, "COOLANT_TEMP": 90.0, "LONG_FUEL_TRIM_1": 2.0}] * 20
    _, columns = read_trip(write_trip(tmp_path / "t.csv", rows))
    checks = by_key(evaluate_checks(config, columns))
    assert checks["voltage"]["status"] == "flag"
    assert checks["ltft"]["status"] == "ok"
    assert checks["coolant"]["status"] == "ok"


def test_missing_pids_are_reported_as_missing(tmp_path, config):
    _, columns = read_trip(write_trip(tmp_path / "t.csv", [{"SPEED": 50.0}] * 5))
    assert {c["status"] for c in evaluate_checks(config, columns)} == {"missing"}


def test_distance_integrates_speed():
    # 100 km/h for 36 s is 1 km.
    times = [float(i) for i in range(37)]
    facts = trip_facts(times, {"SPEED": [100.0] * 37})
    assert facts["distance_km"] == pytest.approx(1.0)
    assert facts["moving_avg_kmh"] == pytest.approx(100.0)


def test_distance_skips_bluetooth_gaps():
    times = [0.0, 1.0, 2.0, 302.0, 303.0]
    facts = trip_facts(times, {"SPEED": [100.0] * 5})
    assert facts["distance_km"] == pytest.approx(3 * 100 / 3600)


def test_fuel_used(bad_trip):
    times, columns = read_trip(bad_trip)
    facts = trip_facts(times, columns)
    assert facts["fuel_used_pct"] == pytest.approx(3.6, abs=0.5)


def test_downsample_caps_points_and_keeps_gaps_as_none():
    times = [float(i) for i in range(1000)]
    values = [None if 100 <= i < 200 else float(i) for i in range(1000)]
    t, c, bucket = downsample(times, {"X": values}, 100)
    assert len(t) == 100
    assert bucket == pytest.approx(10.0, rel=0.05)
    assert c["X"][15] is None
    assert c["X"][0] == pytest.approx(4.5)


def test_rows_from_bad_trip_fixture_have_expected_length(bad_trip):
    times, columns = read_trip(bad_trip)
    assert len(times) == len(bad_trip_rows())
    assert columns["LONG_FUEL_TRIM_1"][0] is None
