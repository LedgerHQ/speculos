import logging
from argparse import Namespace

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
