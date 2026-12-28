from dataclasses import dataclass
from typing import Any, NamedTuple

from ledgered.devices import Devices

Pixel = tuple[int, int]


@dataclass
class Model:
    name: str
    screen_size: tuple[int, int]
    box_position: Pixel
    box_size: tuple[int, int]
    # Colors the screen can display, from black to the lightest one
    colors: tuple[int, ...]
    # Horizontal gap, in pixels, from which two characters are not on the same line of text
    max_blank_space: int
    default_zoom: int = 1


NANO_COLORS = (0x000000, 0xDDDDDD)
APEX_COLORS = (0x000000, 0xFFFFFF)
# 16 levels of gray
GRAY_COLORS = tuple(level * 0x111111 for level in range(16))

MODELS: dict[str, Model] = {
    "nanox": Model("Nano X", (128, 64), (5, 5), (10, 10), NANO_COLORS, max_blank_space=12, default_zoom=2),
    "nanosp": Model("Nano SP", (128, 64), (5, 5), (10, 10), NANO_COLORS, max_blank_space=12, default_zoom=2),
    "stax": Model("Stax", (400, 672), (13, 13), (26, 26), GRAY_COLORS, max_blank_space=24),
    "flex": Model("Flex", (480, 600), (13, 13), (26, 26), GRAY_COLORS, max_blank_space=26),
    "apex_p": Model("Apex P", (300, 400), (13, 13), (26, 26), APEX_COLORS, max_blank_space=12),
}


def is_nano(model: str) -> bool:
    """Tell whether the model is a Nano, with buttons instead of a touchscreen."""
    return Devices.get_by_name(model).is_nano


@dataclass
class DisplayArgs:
    color: str
    model: str
    ontop: bool
    rendering: bool
    keymap: str
    pixel_size: int
    x: int | None
    y: int | None


class ServerArgs(NamedTuple):
    apdu: Any  # ApduServer
    apirun: Any  # Optional[ApiRunner]
    button: Any  # Optional[FakeButton]
    finger: Any  # Optional[FakeFinger]
    seph: Any  # SeProxyHal
    vnc: Any  # Optional[VNC]
