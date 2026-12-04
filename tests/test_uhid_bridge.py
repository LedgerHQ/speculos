import glob
import os
import runpy
import select
import socket
import subprocess
import sys
import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

from speculos.mcu.transport.usb import USB_SIZE

SCRIPT = str(Path(__file__).parents[1] / "tools" / "uhid-bridge.py")
BRIDGE = runpy.run_path(SCRIPT)
Bridge = BRIDGE["Bridge"]
Decoder = BRIDGE["Decoder"]
encode = BRIDGE["encode"]
main = BRIDGE["main"]

APDU = bytes.fromhex("e001000000")
REPLY = bytes.fromhex("0102039000")
ARGV = ["--apdu", "127.0.0.1:9999", "--serial", "0001"]
ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}"


class FakeApdu:
    def __init__(self, replies: dict[bytes, bytes]) -> None:
        self._replies = replies
        self.received: list[bytes] = []
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        self._conn: socket.socket
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self._conn, _ = self._listener.accept()
        self._listener.close()
        while header := self._conn.recv(4, socket.MSG_WAITALL):
            size = int.from_bytes(header, "big")
            self.received.append(self._conn.recv(size, socket.MSG_WAITALL))
            reply = self._replies[self.received[-1]]
            self._conn.sendall((len(reply) - 2).to_bytes(4, "big") + reply)

    def close(self) -> None:
        self._conn.shutdown(socket.SHUT_RDWR)
        self._thread.join()
        self._conn.close()


def _nodes() -> list[Path]:
    uevents = map(Path, glob.glob("/sys/class/hidraw/*/device/uevent"))
    return [uevent.parents[1] for uevent in uevents if "HID_UNIQ=0001" in uevent.read_text().splitlines()]


class TestFraming(unittest.TestCase):
    def test_round_trip(self) -> None:
        for size, count in [(0, 1), (1, 1), (57, 1), (58, 2), (59, 2), (64, 2), (300, 6)]:
            with self.subTest(size=size):
                message = b"\xab" * size
                reports = encode(message)
                self.assertEqual([len(report) for report in reports], [USB_SIZE] * count)
                decoder = Decoder()
                self.assertEqual([decoder.feed(report) for report in reports], [*[None] * (count - 1), message])

    def test_bad_header_raises_then_decodes_next_message(self) -> None:
        report = encode(b"x")[0]
        reports = encode(b"x" * 300)
        cases = {
            "channel": [b"\x02" + report[1:]],
            "command": [report[:2] + b"\x06" + report[3:]],
            "first seq": [encode(b"x" * 100)[1]],
            "repeated seq": [reports[0], reports[0]],
            "skipped seq": [reports[0], reports[2]],
        }
        for case, (*accepted, refused) in cases.items():
            with self.subTest(case):
                decoder = Decoder()
                for good in accepted:
                    decoder.feed(good)
                with self.assertRaises(ValueError):
                    decoder.feed(refused)
                self.assertEqual(decoder.feed(report), b"x")

    def test_decodes_consecutive_messages(self) -> None:
        decoder = Decoder()
        for message in (b"\x01" * 100, b"\x02" * 3):
            self.assertEqual([decoder.feed(report) for report in encode(message)][-1], message)


class TestBridge(unittest.TestCase):
    def test_create2_is_one_event(self) -> None:
        self.assertEqual(len(BRIDGE["create2"]("x", "0001", BRIDGE["VENDOR"], 0x5011)), BRIDGE["EVENT_SIZE"])

    def test_model_sets_pid_and_name(self) -> None:
        for model, pid, name in [
            ("nanosp", 0x5011, "Ledger Nano S Plus"),
            ("nanox", 0x4011, "Ledger Nano X"),
            ("stax", 0x6011, "Ledger Stax"),
            ("flex", 0x7011, "Ledger Flex"),
        ]:
            with self.subTest(model=model):
                bridge = Bridge("127.0.0.1", 9999, "0001", model=model)
                self.assertEqual((bridge.pid, bridge.name), (pid, name))

    def test_command_line_model(self) -> None:
        for extra, expected in [([], (0x5011, "Ledger Nano S Plus")), (["--model", "stax"], (0x6011, "Ledger Stax"))]:
            with self.subTest(extra=extra), patch.object(Bridge, "run", autospec=True) as run:
                main([*ARGV, *extra])
                run.assert_called_once()
                (bridge,) = run.call_args.args
                self.assertEqual((bridge.pid, bridge.name), expected)

    def test_command_line_refuses_bad_arguments(self) -> None:
        for argv in (
            ["--apdu", "127.0.0.1", "--serial", "0001"],
            ["--apdu", "127.0.0.1:port", "--serial", "0001"],
            ["--apdu", "127.0.0.1:9999"],
            [*ARGV, "--model", "nanos"],
            [],
        ):
            with self.subTest(argv=argv):
                with self.assertRaises(SystemExit) as refused:
                    main(argv)
                self.assertEqual(refused.exception.code, 2)

    def test_refused_socket_raises_before_device(self) -> None:
        listener = socket.create_server(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.close()
        with patch.object(os, "open") as opened, self.assertRaises(ConnectionRefusedError):
            Bridge("127.0.0.1", port, "0001").run()
        opened.assert_not_called()


@unittest.skipUnless(os.access("/dev/uhid", os.W_OK), "needs root and /dev/uhid")
class TestUhid(unittest.TestCase):
    def tearDown(self) -> None:
        self.wait_for(lambda: not _nodes())

    def wait_for(self, predicate: Callable[[], object]) -> None:
        deadline = time.monotonic() + 5
        while not predicate():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)

    def node(self) -> Path:
        self.wait_for(_nodes)
        (node,) = _nodes()
        return node

    def exchange(self, node: Path, apdu: bytes) -> bytes | None:
        fd = os.open(f"/dev/{node.name}", os.O_RDWR)
        os.write(fd, encode(apdu)[0])
        self.assertTrue(select.select([fd], [], [], 5)[0])
        report = os.read(fd, USB_SIZE)
        os.close(fd)
        self.assertEqual(len(report), USB_SIZE)
        return Decoder().feed(report)

    def test_apdu_round_trips_through_hidraw(self) -> None:
        server = FakeApdu({APDU: REPLY})
        bridge = threading.Thread(target=Bridge("127.0.0.1", server.port, "0001").run)
        bridge.start()
        node = self.node()
        self.assertIn("HID_ID=0003:00002C97:00005011", (node / "device" / "uevent").read_text().splitlines())
        self.assertEqual((node / "device" / "report_descriptor").read_bytes(), BRIDGE["REPORT_DESCRIPTOR"])
        self.assertEqual(self.exchange(node, APDU), REPLY)

        server.close()
        bridge.join(timeout=5)
        self.assertFalse(bridge.is_alive())

    def test_bad_report_raises(self) -> None:
        server = FakeApdu({})
        raised: list[ValueError] = []

        def run() -> None:
            try:
                Bridge("127.0.0.1", server.port, "0001").run()
            except ValueError as error:
                raised.append(error)

        bridge = threading.Thread(target=run)
        bridge.start()
        fd = os.open(f"/dev/{self.node().name}", os.O_RDWR)
        os.write(fd, b"\x01\x01\x00" + encode(APDU)[0][3:])
        bridge.join(timeout=5)
        os.close(fd)
        server.close()
        self.assertFalse(bridge.is_alive())
        self.assertTrue(raised)

    def test_command_line_logs_each_apdu_and_exits_on_close(self) -> None:
        apdu = bytes(range(20))
        reply = bytes(range(100, 118)) + b"\x90\x00"
        server = FakeApdu({apdu: reply})
        argv = [sys.executable, SCRIPT, "--apdu", f"127.0.0.1:{server.port}", "--serial", "0001"]
        process = subprocess.Popen(argv, stderr=subprocess.PIPE, text=True)  # noqa: S603
        self.assertEqual(self.exchange(self.node(), apdu), reply)

        server.close()
        _, stderr = process.communicate(timeout=5)
        self.assertEqual(process.returncode, 0)
        sent, received = stderr.splitlines()
        self.assertRegex(sent, rf"^{ISO} -> 20 {apdu[:16].hex()}$")
        self.assertRegex(received, rf"^{ISO} <- 20 9000 {reply[:16].hex()}$")
