import obd
import pytest

import logger
from telemetry import PROFILE_DIR, load_config


@pytest.mark.parametrize("profile", sorted(PROFILE_DIR.glob("*.json")), ids=lambda p: p.stem)
def test_every_profile_pid_is_a_mode_01_read(profile):
    config = load_config(profile)
    assert {"label", "vehicle", "checks", "pids"} <= set(config)
    commands = logger.resolve_commands([pid["name"] for pid in config["pids"]])
    assert {cmd.command[:2] for cmd in commands} == {b"01"}


def test_trouble_code_reads_are_allowed():
    logger.assert_read_only(obd.commands.GET_DTC)
    logger.assert_read_only(obd.commands.GET_CURRENT_DTC)


@pytest.mark.parametrize("name", ["CLEAR_DTC", "ELM_VOLTAGE"])
def test_anything_else_is_refused(name):
    with pytest.raises(SystemExit):
        logger.assert_read_only(obd.commands[name])


def test_unknown_pid_name_stops_the_logger():
    with pytest.raises(SystemExit):
        logger.resolve_commands(["NOT_A_PID"])


Q = obd.Unit.Quantity


@pytest.mark.parametrize("value, expected", [
    (None, None),
    (Q(14.19, "volt"), 14.19),
    (Q(83, "degC"), 83.0),
    (Q(7.8125, "percent"), 7.8125),
    ((Q(0.45, "volt"), 2.0), 0.45),
    ([], None),
    (float("nan"), None),
    (float("inf"), None),
    ("text", None),
    (True, 1.0),
])
def test_to_number(value, expected):
    assert logger.to_number(value) == expected
