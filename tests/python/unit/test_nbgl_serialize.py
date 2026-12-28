import struct

import pytest

from speculos.mcu.nbgl_serialize import (
    NbglColor,
    NbglEventType,
    NbglKeyboard,
    NbglKeypad,
    NbglObjType,
    deserialize_nbgl_bytes,
)

TOUCH_MODELS = ["stax", "flex", "apex_p"]
NANO_MODELS = ["nanox", "nanosp"]


def deserialize(model, obj_type, content):
    header = bytes([NbglEventType.NBGL_DRAW_OBJ, 1, obj_type])
    area = struct.pack(">HHHHBB", 0, 0, 100, 50, NbglColor.WHITE, 0)
    return deserialize_nbgl_bytes(model, header + area + content).obj


def check(obj, obj_class, **expected):
    if not isinstance(obj, obj_class):
        raise AssertionError(f"Unexpected object {obj}")
    for name, value in expected.items():
        if getattr(obj, name) != value:
            raise AssertionError(f"Unexpected {name}: {getattr(obj, name)}")


@pytest.mark.parametrize("model", TOUCH_MODELS)
def test_keyboard_on_touchscreen_models(model):
    obj = deserialize(model, NbglObjType.KEYBOARD, struct.pack(">BBBBBI", 0, 2, 1, 1, 0, 0x1234))
    check(obj, NbglKeyboard, upper_case=1, selected_char_index=0, key_mask=0x1234)


@pytest.mark.parametrize("model", NANO_MODELS)
def test_keyboard_on_nano(model):
    obj = deserialize(model, NbglObjType.KEYBOARD, struct.pack(">BBBBBI", 3, 0, 1, 5, 0, 0x1234))
    check(obj, NbglKeyboard, upper_case=False, selected_char_index=5, key_mask=0x1234)


@pytest.mark.parametrize("model", TOUCH_MODELS)
def test_keypad_on_touchscreen_models(model):
    obj = deserialize(model, NbglObjType.KEYPAD, bytes([0, 2, 1, 0, 1, 1]))
    check(
        obj,
        NbglKeypad,
        text_color=NbglColor.BLACK,
        border_color=NbglColor.LIGHT_GRAY,
        enable_backspace=1,
        enable_validate=0,
        enable_digits=1,
        shuffled=1,
    )


@pytest.mark.parametrize("model", NANO_MODELS)
def test_keypad_on_nano(model):
    obj = deserialize(model, NbglObjType.KEYPAD, bytes([1, 0, 1, 7]))
    check(obj, NbglKeypad, enable_backspace=1, enable_validate=0, shuffled=1, selectedKey=7)
