import pytest

from speculos.mcu.display import FrameBuffer
from speculos.mcu.nbgl import NBGL, NbglColor, nbgl_area_t
from speculos.mcu.struct import MODELS


def draw_line(model, width, height, color):
    fb = FrameBuffer(model)
    area = {"x0": 0, "y0": 0, "width": width, "height": height, "color": NbglColor.WHITE, "bpp": 0}
    NBGL(fb, MODELS[model].screen_size, model).hal_draw_line(nbgl_area_t.build(area) + bytes([0, color]))
    return fb.pixels


@pytest.mark.parametrize(
    ("model", "color", "expected"),
    [
        ("stax", NbglColor.LIGHT_GRAY, 0xAAAAAA),
        ("flex", NbglColor.DARK_GRAY, 0x555555),
        ("apex_p", NbglColor.BLACK, 0x000000),
        ("apex_p", NbglColor.WHITE, 0xFFFFFF),
        ("nanox", NbglColor.WHITE, 0xDDDDDD),
    ],
)
def test_line_is_solid_when_the_screen_has_the_color(model, color, expected):
    if draw_line(model, 6, 1, color) != {(x, 0): expected for x in range(6)}:
        raise AssertionError("Unexpected line")


def test_gray_line_is_dotted_on_black_and_white_screen():
    if draw_line("apex_p", 6, 1, NbglColor.LIGHT_GRAY) != {(0, 0): 0, (3, 0): 0}:
        raise AssertionError("Unexpected horizontal line")
    if draw_line("apex_p", 1, 6, NbglColor.LIGHT_GRAY) != {(0, 0): 0, (0, 3): 0}:
        raise AssertionError("Unexpected vertical line")


def test_thick_gray_line_is_reported_on_black_and_white_screen(caplog):
    if draw_line("apex_p", 6, 2, NbglColor.LIGHT_GRAY) or "not drawn" not in caplog.text:
        raise AssertionError("The line should be reported as not drawn")
