"""Read mode 01 through a paired BlueDriver Classic serial service on Linux."""

import logging
import re
import socket
import time

import obd
from obd.protocols.protocol import Message

log = logging.getLogger(__name__)

# Community-documented wire format. CR and the end prompt are literal.
# https://github.com/sjalkote/bluedriver-reverse-engineering#wire-encoding
WIRE = bytes(i if i in (13, 62) else i ^ 0x26 for i in range(256))


class BlueDriver:
    def __init__(self, address: str):
        if not re.fullmatch(r"(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}", address):
            raise ValueError("Invalid Bluetooth address")
        if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
            raise OSError("Python was built without Bluetooth Classic socket support")
        self.sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        self.pages = {}
        try:
            self.sock.settimeout(10)
            self.sock.connect((address, 1))
            identity = self._request(b"LMI")
            if not re.fullmatch(rb"OSAPI v[0-9.]+(?:\s+OK)?", identity):
                raise ValueError("Missing BlueDriver OSAPI identification")
            self.name = "BlueDriver " + identity.splitlines()[0].decode("ascii")
            # Capability pages covering the PIDs used by the supplied profiles.
            for page in (0, 32, 64):
                self.pages[page] = self._page(page)
                if not self.pages[page] & 1:
                    break
        except BaseException:
            self.close()
            raise

    def _request(self, command: bytes) -> bytes:
        if command != b"LMI" and not re.fullmatch(rb"01[0-9A-F]{2}", command):
            raise ValueError("Only single mode 01 reads and adapter identification are allowed")
        self.sock.sendall((command + b"\r").translate(WIRE))
        reply = bytearray()
        deadline = time.monotonic() + (7 if command == b"LMI" else 3)
        while len(reply) < 512:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("No BlueDriver prompt")
            self.sock.settimeout(remaining)
            try:
                chunk = self.sock.recv(512)
            except TimeoutError as error:
                raise TimeoutError(f"BlueDriver did not answer {command.decode()}") from error
            if not chunk:
                raise ConnectionError("BlueDriver disconnected")
            reply.extend(chunk)
            if b">" in chunk:
                return bytes(reply).split(b">", 1)[0].translate(WIRE).strip()
        raise ValueError("BlueDriver response too long")

    def _page(self, base: int) -> int:
        data = bytes.fromhex(self._request(f"01{base:02X}".encode()).decode("ascii"))
        if len(data) != 4:
            raise ValueError("Invalid supported PID list")
        return int.from_bytes(data, "big")

    def supports(self, cmd: obd.OBDCommand) -> bool:
        if not re.fullmatch(rb"01[0-9A-F]{2}", cmd.command):
            return False
        pid = int(cmd.command[2:], 16)
        if not pid or not cmd.bytes:
            return False
        base = (pid - 1) // 32 * 32
        return bool(self.pages.get(base, 0) & (1 << (base + 32 - pid)))

    def query(self, cmd: obd.OBDCommand) -> obd.OBDResponse:
        empty = obd.OBDResponse(cmd)
        if not self.is_connected():
            return empty
        try:
            if not self.supports(cmd):
                return empty
            reply = self._request(cmd.command)
        except (OSError, ValueError) as error:
            log.warning("BlueDriver connection lost: %s", error)
            self.close()
            return empty
        if b"\r" in reply or b"\n" in reply:
            return empty
        try:
            data = bytearray.fromhex(reply.decode("ascii"))
        except ValueError:
            return empty
        # The adapter strips the positive response service and PID. Restore
        # both for python-OBD, rejecting short replies before it pads them.
        if len(data) != cmd.bytes - 2:
            return empty
        message = Message([])
        message.ecu = obd.ECU.ENGINE
        message.data = bytearray([0x41, int(cmd.command[2:], 16)]) + data
        return cmd([message])

    def protocol_name(self):
        return self.name

    def is_connected(self):
        return self.sock.fileno() >= 0

    def close(self):
        self.sock.close()
