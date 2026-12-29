import logging
from argparse import Namespace
from types import SimpleNamespace

import pytest

from speculos import main


@pytest.mark.parametrize(
    "api_level, message",
    [
        (22, "API level 22 is no longer supported, please rebuild the app with a more recent SDK"),
        (99, "API level 99 is not supported on nanox: sharedlib/nanox-api-level-shared-99.elf not found"),
    ],
)
def test_unsupported_api_level(api_level, message, caplog, monkeypatch):
    monkeypatch.setattr(main.logger, "propagate", True)
    args = Namespace(debug=False, trace=False, pki_prod=False, model="nanox", apiLevel=api_level)

    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as exc:
        main.run_qemu(None, None, args)

    if exc.value.code != 1:
        raise ValueError(f"Expected exit code 1, got {exc.value.code}")
    if caplog.messages != [message]:
        raise ValueError(f"Unexpected messages: {caplog.messages}")


@pytest.mark.parametrize("options", [[], ["-a", "0"]])
def test_api_level_is_required_for_sdk_master(options, caplog, monkeypatch):
    sections = SimpleNamespace(target="nanox", api_level="0")
    monkeypatch.setattr(main, "LedgerBinaryApp", lambda path: SimpleNamespace(sections=sections))
    monkeypatch.setattr(main.logger, "propagate", True)
    monkeypatch.setattr("sys.argv", ["speculos", "app.elf", *options])

    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit):
        main.main()

    message = "API level not detected from elf, please specify it with --apiLevel"
    if [record.message for record in caplog.records if record.levelno == logging.ERROR] != [message]:
        raise ValueError(f"Unexpected messages: {caplog.messages}")
