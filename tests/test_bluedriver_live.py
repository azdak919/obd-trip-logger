"""Exercise read-only BlueDriver sessions without a radio or a car."""

from unittest.mock import Mock

import obd
import pytest

import bluedriver_live
import logger

PORT = "bluedriver:00:00:00:00:00:00"


class SerialService:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.sent = []
        self.closed = False

    def settimeout(self, seconds):
        assert seconds > 0

    def connect(self, target):
        assert target == ("00:00:00:00:00:00", 1)

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, size):
        chunk = next(self.replies)
        if isinstance(chunk, Exception):
            raise chunk
        return chunk.translate(bluedriver_live.WIRE)

    def close(self):
        self.closed = True

    def fileno(self):
        return -1 if self.closed else 1


def radio(monkeypatch, *sessions):
    # Some Python builds on CI have no Bluetooth socket constants.
    monkeypatch.setattr(bluedriver_live, "socket", Mock(socket=Mock(side_effect=sessions)))


def test_missing_bluetooth_in_python_is_reported(monkeypatch):
    monkeypatch.setattr(bluedriver_live, "socket", object())
    with pytest.raises(OSError, match="Bluetooth Classic"):
        bluedriver_live.BlueDriver(PORT.split(":", 1)[1])


def session(*measurements):
    return SerialService([b"OSAPI v2.", b"39\rOK\r>", b"BE 3F A8 13 \r>", b"90 1F B0 11 \r>",
                          b"FE DC A0 51 \r>", *measurements])


def test_fragmented_reads_use_python_obd_decoders(monkeypatch):
    service = session(b"0A ", b"68 \r", b">", b"00 \r>", b"87 \r>", b"35 A2 \r>")
    radio(monkeypatch, service)
    conn = logger.connect(PORT)
    assert conn.protocol_name() == "BlueDriver OSAPI v2.39"
    assert not conn.supports(obd.commands.O2_B1S1)
    assert conn.supports(obd.commands.O2_B1S2)
    for cmd, expected in [(obd.commands.RPM, 666), (obd.commands.SPEED, 0),
                          (obd.commands.COOLANT_TEMP, 95), (obd.commands.CONTROL_MODULE_VOLTAGE, 13.73)]:
        assert logger.to_number(conn.query(cmd).value) == pytest.approx(expected)
    assert service.sent[0] == b"jko\r"
    assert service.sent[4] == b"\x16\x17\x16e\r"
    conn.close()
    assert service.closed


def test_intake_and_outside_temperatures_are_distinct(monkeypatch):
    service = session(b"5A \r>", b"2D \r>")
    radio(monkeypatch, service)
    conn = logger.connect(PORT)
    # python-OBD spells the ambient PID AMBIANT_AIR_TEMP.
    assert logger.to_number(conn.query(obd.commands.INTAKE_TEMP).value) == 50
    assert logger.to_number(conn.query(obd.commands.AMBIANT_AIR_TEMP).value) == 5
    assert [b.translate(bluedriver_live.WIRE) for b in service.sent[-2:]] == [b"010F\r", b"0146\r"]


def test_no_writes_or_code_queries(monkeypatch):
    service = session()
    radio(monkeypatch, service)
    conn = logger.connect(PORT)
    for cmd in (obd.commands.CLEAR_DTC, obd.commands.GET_DTC, obd.commands.GET_CURRENT_DTC,
                obd.commands.ELM_VOLTAGE, obd.commands.O2_B1S1):
        assert conn.query(cmd).is_null()
    for raw in (b"04", b"010C\r04", b"010C0D", b"ATZ"):
        with pytest.raises(ValueError):
            conn._request(raw)
    assert len(service.sent) == 4


def test_rejects_incomplete_or_ambiguous_measurements(monkeypatch):
    radio(monkeypatch, session(b"NO DATA\r>", b"01\r>", b"01 02\r03 04\r>", b"GG GG\r>"))
    conn = logger.connect(PORT)
    for _ in range(4):
        assert conn.query(obd.commands.RPM).is_null()
    assert conn.is_connected()


@pytest.mark.parametrize("failure", [b"", TimeoutError()])
def test_disconnect_then_fresh_session(monkeypatch, failure):
    first = session(failure)
    second = session(b"0F A0\r>")
    radio(monkeypatch, first, second)
    conn = logger.connect(PORT)
    assert conn.query(obd.commands.RPM).is_null()
    assert first.closed and not conn.is_connected()
    state = Mock(data={"reconnects": 0})
    conn = logger.reconnect(PORT, state, Mock())
    assert logger.to_number(conn.query(obd.commands.RPM).value) == 1000


@pytest.mark.parametrize("replies", [[b"?\r>"], [b"OSAPI v2.39\rOK\r>", b"NO DATA\r>"]])
def test_adapter_alone_is_not_a_vehicle_connection(monkeypatch, replies):
    service = SerialService(replies)
    radio(monkeypatch, service)
    assert logger.connect(PORT) is None
    assert service.closed
