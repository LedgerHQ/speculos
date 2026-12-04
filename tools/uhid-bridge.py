#!/usr/bin/env python3
"""Usage: ./tools/uhid-bridge.py --apdu 127.0.0.1:9999 --serial 0001"""

import argparse
import logging
import os
import select
import socket
import struct
from datetime import datetime

from speculos.mcu.transport.usb import HID, USB_SIZE, HIDPacket, hid_header

UHID_DESTROY = 1
UHID_OUTPUT = 6
UHID_CREATE2 = 11
UHID_INPUT2 = 12
EVENT_SIZE = 4376

# vendor usage page 0xFF00, 64-byte input and output reports
REPORT_DESCRIPTOR = bytes.fromhex("0600ff 0901 a101 0903 1500 26ff00 7508 9540 8108 0904 1500 26ff00 7508 9540 9108 c0")

VENDOR = 0x2C97
# https://github.com/LedgerHQ/ts-libs/blob/ee6443dcf742f07f1c27bf9ac740f3d58a4f8346/libs/devices/src/index.ts
MODELS: dict[str, tuple[int, str]] = {
    "nanosp": (0x5011, "Ledger Nano S Plus"),
    "nanox": (0x4011, "Ledger Nano X"),
    "stax": (0x6011, "Ledger Stax"),
    "flex": (0x7011, "Ledger Flex"),
}

log = logging.getLogger(__name__)


def create2(name: str, serial: str, vendor: int, product: int) -> bytes:
    return (
        struct.pack("<I", UHID_CREATE2)
        + name.encode().ljust(128, b"\0")
        + b"".ljust(64, b"\0")
        + serial.encode().ljust(64, b"\0")
        + struct.pack("<HHIIII", len(REPORT_DESCRIPTOR), 0x03, vendor, product, 0, 0)
        + REPORT_DESCRIPTOR.ljust(4096, b"\0")
    )


def input2(report: bytes) -> bytes:
    return struct.pack("<IH", UHID_INPUT2, len(report)) + report


def destroy() -> bytes:
    return struct.pack("<I", UHID_DESTROY)


def output(event: bytes) -> bytes | None:
    (kind,) = struct.unpack_from("<I", event)
    if kind != UHID_OUTPUT:
        return None
    (size,) = struct.unpack_from("<H", event, 4100)
    return event[4 : 4 + size]


def encode(message: bytes) -> list[bytes]:
    reports: list[bytes] = []
    offset = 0
    while not reports or offset < len(message):
        seq = len(reports)
        header = hid_header.build({"channel": HID.USB_CHANNEL, "command": HID.USB_COMMAND, "seq": seq, "length": len(message)})
        if seq != 0:
            header = header[:-2]
        chunk = message[offset : offset + USB_SIZE - len(header)]
        reports.append((header + chunk).ljust(USB_SIZE, b"\x00"))
        offset += len(chunk)
    return reports


class Decoder:
    def __init__(self) -> None:
        self._packet = HIDPacket()

    def feed(self, report: bytes) -> bytes | None:
        hid = hid_header.parse(report)
        if (hid.channel, hid.command, hid.seq) != (HID.USB_CHANNEL, HID.USB_COMMAND, self._packet.seq):
            error = ValueError(f"header {report[:5].hex()}, expected seq {self._packet.seq}")
            self._packet.reset(0)
            raise error
        if hid.seq == 0:
            self._packet.reset(hid.length)
            self._packet.append_data(report[hid_header.sizeof() :])
        else:
            self._packet.append_data(report[hid_header.sizeof() - 2 :])
        if not self._packet.complete():
            return None
        message = self._packet.data
        self._packet.reset(0)
        return message


class Bridge:
    def __init__(self, apdu_host: str, apdu_port: int, serial: str, model: str = "nanosp") -> None:
        self.address = (apdu_host, apdu_port)
        self.serial = serial
        self.pid, self.name = MODELS[model]

    def run(self) -> None:
        with socket.create_connection(self.address) as sock:
            fd = os.open("/dev/uhid", os.O_RDWR)
            try:
                os.write(fd, create2(self.name, self.serial, VENDOR, self.pid))
                _serve(fd, sock)
            finally:
                os.write(fd, destroy())
                os.close(fd)


def _serve(fd: int, sock: socket.socket) -> None:
    decoder = Decoder()
    watched: list[int | socket.socket] = [fd, sock]
    while sock not in select.select(watched, [], [])[0]:
        report = output(os.read(fd, EVENT_SIZE))
        if report is None:
            continue
        if len(report) == USB_SIZE + 1:
            report = report[1:]
        apdu = decoder.feed(report)
        if apdu is None:
            continue
        log.info("%s -> %d %s", _now(), len(apdu), apdu[:16].hex())
        reply = _exchange(sock, apdu)
        if reply is None:
            return
        log.info("%s <- %d %s %s", _now(), len(reply), reply[-2:].hex(), reply[:16].hex())
        for chunk in encode(reply):
            os.write(fd, input2(chunk))


def _now() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _exchange(sock: socket.socket, apdu: bytes) -> bytes | None:
    sock.sendall(len(apdu).to_bytes(4, "big") + apdu)
    header = sock.recv(4, socket.MSG_WAITALL)
    if len(header) < 4:
        return None
    size = int.from_bytes(header, "big") + 2
    reply = sock.recv(size, socket.MSG_WAITALL)
    return reply if len(reply) == size else None


def _address(value: str) -> tuple[str, int]:
    host, port = value.rsplit(":", 1)
    return host, int(port)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apdu", type=_address, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--model", choices=MODELS, default="nanosp")
    args = parser.parse_args(argv)
    host, port = args.apdu
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    Bridge(host, port, args.serial, model=args.model).run()


if __name__ == "__main__":
    main()
