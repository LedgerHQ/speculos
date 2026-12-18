import logging
import os
import struct
import sys
import threading
import time
from collections import namedtuple
from collections.abc import Callable
from enum import IntEnum
from pathlib import Path
from socket import socket
from typing import Any

from speculos.observer import BroadcastInterface, TextEvent

from .automation import Automation
from .display import DisplayNotifier, IODevice
from .nbgl import NBGL
from .nbgl_serialize import deserialize_nbgl_bytes
from .ocr import OCR
from .readerror import ReadError
from .transport import TransportType, build_transport


class SephTag(IntEnum):
    BUTTON_PUSH_EVENT = 0x05
    FINGER_EVENT = 0x0C
    DISPLAY_PROCESSED_EVENT = 0x0D
    TICKER_EVENT = 0x0E
    CAPDU_EVENT = 0x16

    MCU = 0x31
    TAG_NFC_POWER = 0x34
    TAG_BLE_SEND = 0x38
    TAG_BLE_RADIO_POWER = 0x44
    SE_POWER_OFF = 0x46
    USB_CONFIG = 0x4F
    USB_EP_PREPARE = 0x50

    NFC_RAPDU = 0x4A
    NFC_POWER = 0x34

    REQUEST_STATUS = 0x52
    RAPDU = 0x53
    PLAY_TUNE = 0x56

    DBG_SCREEN_DISPLAY_STATUS = 0x5E
    PRINTC_STATUS = 0x5F
    NBGL_SEND_SPECULOS_TEXT_LINE = 0x5A

    GENERAL_STATUS = 0x60
    GENERAL_STATUS_LAST_COMMAND = 0x0000
    SCREEN_DISPLAY_STATUS = 0x65
    PRINTF_STATUS = 0x66
    SCREEN_DISPLAY_RAW_STATUS = 0x69

    FINGER_EVENT_TOUCH = 0x01
    FINGER_EVENT_RELEASE = 0x02

    # Speculos only, defined in speculos/src/bolos/bagl.c
    BAGL_DRAW_RECT = 0xF1
    BAGL_DRAW_BITMAP = 0xF2

    # Speculos only, defined in speculos/src/bolos/nbgl.c
    NBGL_DRAW_HORIZONTAL_LINE = 0xF9
    NBGL_DRAW_RECT = 0xFA
    NBGL_REFRESH = 0xFB
    NBGL_DRAW_LINE = 0xFC
    NBGL_DRAW_IMAGE = 0xFD
    NBGL_DRAW_IMAGE_FILE = 0xFE
    NBGL_DRAW_IMAGE_RLE = 0xFF
    NBGL_SERIALIZED_EVENT = 0x5C


TICKER_DELAY = 0.1

RenderMethods = namedtuple("RenderMethods", "PROGRESSIVE FLUSHED")
RENDER_METHOD = RenderMethods(0, 1)


class TimeTickerDaemon(threading.Thread):
    def __init__(
        self,
        add_tick: Callable,
        wait_until_tick_is_processed: Callable,
        *args,
        **kwargs,
    ):
        """
        Initializes the Ticker Daemon
        The goal of this daemon is to emulate the time spent in the application by sending it
        ticker events at a regular interval TICKER_DELAY.
        This daemon can be paused and resumed through its API to stop the flow of time in the MCU

        :param add_tick: The callback function to add a Ticker Event to the packet manager
        :type add_tick: Backend
        """
        super().__init__(name="time_ticker", daemon=True)
        self.paused = False
        self._paused = False
        self._resume_cond = threading.Condition()
        self.add_tick = add_tick
        self.wait_until_tick_is_processed = wait_until_tick_is_processed

    def pause(self):
        """
        Pause time emulation done by the daemon, no ticker event will be sent until resume
        """
        self.paused = True

        # Wait until the daemon is really paused before returning.
        # To make sure last daemon tick has been sent and fully processed.
        while not self._paused:
            time.sleep(0.1)

    def resume(self):
        """
        Resume time emulation done by the daemon
        """
        self.paused = False
        with self._resume_cond:
            self._resume_cond.notify()

    def _wait_if_time_paused(self):
        """
        Internal function to handle the pause
        """
        while self.paused:
            self.wait_until_tick_is_processed()
            self._paused = True
            with self._resume_cond:
                self._resume_cond.wait()
        self._paused = False

    def run(self):
        """
        Main thread function
        """
        while True:
            self._wait_if_time_paused()
            self.add_tick()
            time.sleep(TICKER_DELAY)


class SocketHelper(threading.Thread):
    def __init__(self, sock: socket, status_event: threading.Event, *args, **kwargs):
        super().__init__(name="packet", daemon=True)
        self.socket = sock
        self.sending_lock = threading.Lock()
        self.queue_condition = threading.Condition()
        self.queue: list[tuple[SephTag, bytes]] = []
        self.status_event = status_event
        self.logger = logging.getLogger("seproxyhal.packet")
        self.stop = False
        self.ticks_count = 0
        self.tick_requested = False

    def _recvall(self, size: int):
        data = b""
        while size > 0:
            try:
                tmp = self.socket.recv(size)
            except ConnectionResetError:
                tmp = b""

            if len(tmp) == 0:
                self.logger.debug("fd closed")
                return None
            data += tmp
            size -= len(tmp)
        return data

    def get_tick_count(self):
        return self.ticks_count

    def read_packet(self):
        data = self._recvall(3)
        if data is None:
            return None, None, None

        tag = data[0]
        size = int.from_bytes(data[1:3], "big")

        data = self._recvall(size)
        if data is None:
            return None, None, None
        if len(data) != size:
            raise ValueError("Data length does not match expected size")

        return tag, size, data

    def send_packet(self, tag: SephTag, data: bytes = b""):
        """Send a packet to the app."""

        size: bytes = len(data).to_bytes(2, "big")
        packet: bytes = tag.to_bytes(1, "big") + size + data
        with self.sending_lock:
            self.logger.debug(f"send {packet.hex()}")
            try:
                self.socket.sendall(packet)
            except BrokenPipeError:
                self.stop = True
            except OSError:
                self.stop = True

    def queue_packet(self, tag: SephTag, data: bytes = b"", priority: bool = False):
        """
        Append a packet to the queue of packets to be sent.

        This function is meant to called by other threads.
        """

        if not priority:
            self.queue.append((tag, data))
        else:
            # Some status packets expect a specific event to be answered before
            # any other events. Put it at the beginning of the queue.
            self.queue.insert(0, (tag, data))

        # notify this thread that a new packet is available
        with self.queue_condition:
            self.queue_condition.notify()

    def wait_until_tick_is_processed(self):
        # Wait until the app has finished processing the tick
        while self.tick_requested or self.queue or not self.status_event.is_set():
            self.status_event.wait()

    def add_tick(self, wait_until_tick_is_processed=False):
        """Request sending of a ticker event to the app"""
        self.tick_requested = True

        # notify this thread that a new event is available
        with self.queue_condition:
            self.queue_condition.notify()

        if wait_until_tick_is_processed:
            self.wait_until_tick_is_processed()

    def run(self):
        while not self.stop:
            # wait for a event in the queue or a tick to be available
            with self.queue_condition:
                while len(self.queue) == 0 and not self.tick_requested:
                    self.queue_condition.wait()

            # wait for a status notification
            while not self.status_event.is_set():
                self.status_event.wait()
            self.status_event.clear()

            if len(self.queue):
                tag, data = self.queue.pop(0)
            elif self.tick_requested:
                tag, data = SephTag.TICKER_EVENT, b""
            else:
                raise RuntimeError("Unexpected state: no ticker nor event to send on socket")

            self.send_packet(tag, data)

            if tag == SephTag.TICKER_EVENT:
                self.ticks_count += 1
                self.tick_requested = False

        self.logger.debug("exiting")


class SeProxyHal(IODevice):
    def __init__(
        self,
        sock: socket,
        model: str,
        automation: Automation | None = None,
        automation_server: BroadcastInterface | None = None,
        transport: TransportType = TransportType.HID,
        verbose: bool = False,
        sound: bool = False,
    ):
        self._socket = sock
        self.model = model
        self.logger = logging.getLogger("seproxyhal")
        self.printf_queue = ""
        self.automation = automation
        self.automation_server = automation_server
        self.events: list[TextEvent] = []
        self.need_nbgl_refresh = False
        self.is_last_draw_nbgl = False
        self.nbgl_speculos_text_lines_enabled = False
        self.current_nbgl_text_line = ""
        self.verbose = verbose
        self.sound = sound
        self._tunes: dict[str, Any] = {}

        self.status_event = threading.Event()
        self.socket_helper = SocketHelper(self._socket, self.status_event)
        self.socket_helper.start()

        self.time_ticker_thread = TimeTickerDaemon(self.socket_helper.add_tick, self.socket_helper.wait_until_tick_is_processed)
        self.time_ticker_thread.start()

        self.transport = build_transport(self.socket_helper.queue_packet, transport)

        self.ocr = OCR(model)

        # A list of callback methods when an APDU response is received
        self.apdu_callbacks: list[Callable[[bytes], None]] = []

    @property
    def file(self):
        return self._socket

    def apply_automation_helper(self, event: TextEvent):
        if self.automation_server:
            self.automation_server.broadcast(event)

        if self.automation:
            actions = self.automation.get_actions(event.text, event.x, event.y)
            for action in actions:
                self.logger.debug(f"applying automation {action}")
                key, args = action[0], action[1:]
                if key == "button":
                    self.handle_button(*args)
                elif key == "finger":
                    self.handle_finger(*args)
                elif key == "setbool":
                    self.automation.set_bool(*args)
                elif key == "exit":
                    self.file.close()
                    sys.exit(0)
                else:
                    raise AssertionError()

    def apply_automation(self):
        for event in self.events:
            self.apply_automation_helper(event)
        self.events = []

    def _cleanup(self, notifier: DisplayNotifier):
        notifier.remove_notifier(self.fileno)
        self.file.close()

    def _play_tune(self, name: str) -> None:
        """Play a tune wav file through QtMultimedia (needs the Qt event loop)."""
        from PyQt6.QtCore import QLoggingCategory, QUrl
        from PyQt6.QtMultimedia import QSoundEffect

        if not self._tunes:
            # Hide the FFmpeg backend banner; QT_LOGGING_RULES still overrides it.
            QLoggingCategory.setFilterRules("qt.multimedia.ffmpeg.info=false")

        effect = self._tunes.get(name)
        if effect is None:
            wavefile = Path(__file__).parent / "tunes" / f"{name}.wav"
            if not wavefile.exists():
                return
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(str(wavefile)))

            def on_status_changed() -> None:
                if effect.status() == QSoundEffect.Status.Error:
                    self.logger.warning(f"Unable to play {wavefile}")

            effect.statusChanged.connect(on_status_changed)
            # Keep a reference: a collected QSoundEffect stops playing.
            self._tunes[name] = effect
        effect.play()

    def can_read(self, screen: DisplayNotifier):
        """
        Handle packet sent by the app.

        This function is called thanks to a screen QSocketNotifier.
        """
        tag, size, data = self.socket_helper.read_packet()
        if data is None:
            self._cleanup(screen)
            raise ReadError("fd closed")

        self.logger.debug(f"received (tag: {tag:#04x}, size: {size:#04x}): {data!r}")

        if tag == SephTag.GENERAL_STATUS:
            if int.from_bytes(data[:2], "big") == SephTag.GENERAL_STATUS_LAST_COMMAND:
                if self.need_nbgl_refresh:
                    self.need_nbgl_refresh = False

                    # Update the screenshot, we'll upload its associated events shortly
                    screen.display.nbgl_gl.update_screenshot()
                    screen.display.nbgl_gl.update_public_screenshot()

                if self.is_last_draw_nbgl is False and screen.display.screen_update():
                    if screen.display.model in ["nanox", "nanosp"]:
                        self.events += self.ocr.get_events()
                elif self.is_last_draw_nbgl:
                    self.events += self.ocr.get_events()

                # Apply automation rules after having received a GENERAL_STATUS_LAST_COMMAND tag. It allows the
                # screen to be updated before broadcasting the events.
                if self.events:
                    self.apply_automation()

                # signal the sending thread that a status has been received
                self.status_event.set()

            else:
                self.logger.error(f"unknown subtag: {data[:2]!r}")
                sys.exit(0)

        elif tag in [
            SephTag.SCREEN_DISPLAY_STATUS,
            SephTag.DBG_SCREEN_DISPLAY_STATUS,
            SephTag.BAGL_DRAW_RECT,
        ]:
            self.logger.debug(f"DISPLAY_STATUS {data!r}")
            self.is_last_draw_nbgl = False
            if screen.display.model not in ["nanox", "nanosp"] or tag == SephTag.BAGL_DRAW_RECT:
                events = screen.display.display_status(data)
                self.events += events
            if tag != SephTag.BAGL_DRAW_RECT:
                self.socket_helper.send_packet(SephTag.DISPLAY_PROCESSED_EVENT)

        elif tag in [SephTag.SCREEN_DISPLAY_RAW_STATUS, SephTag.BAGL_DRAW_BITMAP]:
            self.logger.debug("SephTag.SCREEN_DISPLAY_RAW_STATUS")
            screen.display.display_raw_status(data)
            self.is_last_draw_nbgl = False
            if screen.display.model in ["nanox", "nanosp"]:
                self.ocr.analyze_bitmap(data, True)
            if tag != SephTag.BAGL_DRAW_BITMAP:
                self.socket_helper.send_packet(SephTag.DISPLAY_PROCESSED_EVENT)
            if screen.display.rendering == RENDER_METHOD.PROGRESSIVE:
                screen.display.screen_update()

        elif tag == SephTag.NBGL_SEND_SPECULOS_TEXT_LINE:
            self.nbgl_speculos_text_lines_enabled = True
            # Extract text content, replacing the bytes that are not valid UTF-8.
            try:
                text = data[:-8].decode("utf-8")
            except UnicodeDecodeError:
                self.logger.warning(f"invalid UTF-8 in NBGL text line: {data[:-8]!r}")
                text = data[:-8].decode("utf-8", errors="replace")
            # Extract coordinates
            coordinates = data[-8:]
            x, y, w, h = struct.unpack(">4H", coordinates)
            self.ocr.add_text(text, x, y, w, h)

        elif tag == SephTag.PRINTF_STATUS or tag == SephTag.PRINTC_STATUS:
            for b in [chr(b) for b in data]:
                if b == "\n":
                    self.logger.info(f"printf: {self.printf_queue}")
                    self.printf_queue = ""
                else:
                    self.printf_queue += b

        elif tag == SephTag.RAPDU:
            screen.display.forward_to_apdu_client(data)
            for c in self.apdu_callbacks:
                c(data)

        elif tag == SephTag.USB_CONFIG:
            self.transport.config(data)

        elif tag == SephTag.USB_EP_PREPARE:
            data = self.transport.prepare(data)
            if data:
                for c in self.apdu_callbacks:
                    c(data)
                screen.display.forward_to_apdu_client(data)

        elif tag == SephTag.MCU:
            pass

        elif tag == SephTag.TAG_NFC_POWER:
            pass

        elif tag == SephTag.TAG_BLE_SEND:
            pass

        elif tag == SephTag.TAG_BLE_RADIO_POWER:
            self.logger.warning("ignoring BLE tag")

        elif tag == SephTag.SE_POWER_OFF:
            self.logger.warning("received tag SE_POWER_OFF, exiting")
            self._cleanup(screen)
            raise ReadError("SE_POWER_OFF")

        elif tag == SephTag.REQUEST_STATUS:
            # Ignore calls to io_seproxyhal_request_mcu_status()
            pass

        elif tag == SephTag.PLAY_TUNE:
            TUNES_NAMES = {
                1: "TUNE_BOOT",
                2: "TUNE_CHARGING",
                3: "TUNE_LEDGER_MOMENT",
                4: "TUNE_ERROR",
                5: "TUNE_NEUTRAL",
                6: "TUNE_LOCK",
                7: "TUNE_SUCCESS",
                8: "TUNE_LOOK_AT_ME",
                9: "TUNE_TAP_CASUAL",
                10: "TUNE_TAP_NEXT",
                11: "TUNE_CARD_CONNECT",
            }

            if self.sound:
                tune_id = data[0]
                # Ignore invalid tune id
                if tune_id in TUNES_NAMES:
                    self.logger.info(f"🔊 Play tune: {TUNES_NAMES[tune_id]}")
                    # Play the tune
                    self._play_tune(TUNES_NAMES[tune_id])
                else:
                    self.logger.warning(f"Unknown tune id: {tune_id}")

        elif tag == SephTag.NBGL_SERIALIZED_EVENT:
            # Deserialize NBGL event bytes
            #
            # NBGL serialized events are not enabled in the targets libshared.
            # However, speculos has the capability to parse them, and could exploit them
            # in the future.
            is_stax = self.model == "stax"
            event = deserialize_nbgl_bytes(is_stax, data)
            self.logger.info(event)

        elif tag == SephTag.NBGL_DRAW_RECT:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            self.events += screen.display.nbgl_gl.hal_draw_rect(data)

        elif tag == SephTag.NBGL_REFRESH:
            screen.display.nbgl_gl.refresh(data)
            # Stax/Flex only
            # We have need_nbgl_refresh the screen, remember it for the next time we have SephTag.GENERAL_STATUS
            # then we'll perform a screen update and make public the resulting screenshot
            self.need_nbgl_refresh = True
            self.is_last_draw_nbgl = True

        elif tag == SephTag.NBGL_DRAW_HORIZONTAL_LINE:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            screen.display.nbgl_gl.hal_draw_horizontal_line(data)

        elif tag == SephTag.NBGL_DRAW_LINE:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            screen.display.nbgl_gl.hal_draw_line(data)

        elif tag == SephTag.NBGL_DRAW_IMAGE:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            # Do not analyze raw image,
            # if the text was already sent through a NBGL text line event.
            if self.nbgl_speculos_text_lines_enabled is False:
                self.ocr.analyze_bitmap(data, False)
            screen.display.nbgl_gl.hal_draw_image(data)

        elif tag == SephTag.NBGL_DRAW_IMAGE_RLE:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            # Do not analyze raw image,
            # if the text was already sent through a NBGL text line event.
            if self.nbgl_speculos_text_lines_enabled is False:
                self.ocr.analyze_bitmap(data, False)
            screen.display.nbgl_gl.hal_draw_image_rle(data)

        elif tag == SephTag.NBGL_DRAW_IMAGE_FILE:
            if not isinstance(screen.display.nbgl_gl, NBGL):
                raise ValueError("Display is not an instance of NBGL")
            screen.display.nbgl_gl.hal_draw_image_file(data)

        elif tag == SephTag.NFC_RAPDU:
            data = self.transport.handle_rapdu(data)
            if data is not None:
                for c in self.apdu_callbacks:
                    c(data)
                screen.display.forward_to_apdu_client(data)

        else:
            self.logger.error(f"unknown tag: {tag:#x}")
            sys.exit(0)

    def handle_button(self, button: int, pressed: bool):
        """Forward button press/release from the GUI to the app."""

        if pressed:
            self.socket_helper.queue_packet(SephTag.BUTTON_PUSH_EVENT, (button << 1).to_bytes(1, "big"))
        else:
            self.socket_helper.queue_packet(SephTag.BUTTON_PUSH_EVENT, (0 << 1).to_bytes(1, "big"))

    def handle_finger(self, x: int, y: int, pressed: bool):
        """Forward finger press/release from the GUI to the app."""

        if pressed:
            packet = SephTag.FINGER_EVENT_TOUCH.to_bytes(1, "big")
        else:
            packet = SephTag.FINGER_EVENT_RELEASE.to_bytes(1, "big")
        if self.verbose:
            finger_log = os.environ.get("SPECULOS_FINGER_LOG")
            if finger_log:
                action = "press" if pressed else "release"
                with open(finger_log, "a") as f:
                    f.write(f"{action},{x},{y},{time.monotonic():.4f}\n")
            elif pressed:
                self.logger.info(f"Finger press at: {x},{y}")
        packet += x.to_bytes(2, "big")
        packet += y.to_bytes(2, "big")

        self.socket_helper.queue_packet(SephTag.FINGER_EVENT, packet)

    def handle_ticker_request(self, action):
        if action == "pause":
            self.time_ticker_thread.pause()
        elif action == "resume":
            self.time_ticker_thread.resume()
        elif action == "single-step":
            self.time_ticker_thread.add_tick(wait_until_tick_is_processed=True)

    def handle_wait(self, delay: float):
        """Wait for a specified delay, taking account real time seen by the app."""
        expected_ticks = int(delay / TICKER_DELAY)
        if not self.time_ticker_thread.paused:
            start = self.socket_helper.ticks_count
            while (self.socket_helper.ticks_count - start) < expected_ticks:
                time.sleep(TICKER_DELAY)
        else:
            for _ in range(expected_ticks):
                self.time_ticker_thread.add_tick(wait_until_tick_is_processed=True)

    def to_app(self, packet: bytes):
        """
        Forward raw APDU to the app.

        Packets can be forwarded directly to the SE thanks to
        SephTag.CAPDU_EVENT, but it doesn't work with messages are larger
        than G_io_seproxyhal_spi_buffer. Emulating a basic USB stack is more
        reliable, see issue #11.
        """

        if packet.startswith(b"RAW!") and len(packet) > 4:
            tag, packet = packet[4], packet[5:]
            self.socket_helper.queue_packet(SephTag(tag), packet)
        else:
            self.transport.send(packet)

    def get_tick_count(self):
        return self.socket_helper.get_tick_count()
