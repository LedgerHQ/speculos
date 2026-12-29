import logging
from types import SimpleNamespace

import pytest

from speculos import main


def binary(target):
    return SimpleNamespace(sections=SimpleNamespace(target=target))


@pytest.mark.parametrize(("target", "model"), [("nanos2", "nanosp"), ("flex", "flex")])
def test_model_of_supported_target(target, model):
    if main.get_elf_model(binary(target), "app.elf") != model:
        raise AssertionError("Unexpected model")


@pytest.mark.parametrize(
    ("target", "message"),
    [
        (None, "Device model not detected from lib.elf"),
        ("nanos", "Unsupported model 'nanos' in lib.elf"),
    ],
)
def test_error_names_the_elf(target, message, caplog, monkeypatch):
    monkeypatch.setattr(main.logger, "propagate", True)
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit):
        main.get_elf_model(binary(target), "lib.elf")
    if caplog.messages != [message]:
        raise AssertionError(f"Unexpected messages: {caplog.messages}")
