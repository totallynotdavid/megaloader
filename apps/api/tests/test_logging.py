import logging

from collections.abc import Callable
from types import ModuleType

import pytest


HOSTILE = "pixeldrain.com\nINFO - forged entry\r\nERROR - another"


@pytest.mark.parametrize("log_format", ["json", "text"])
def test_user_values_stay_on_one_log_line(
    load_app: Callable[..., ModuleType],
    capsys: pytest.CaptureFixture[str],
    log_format: str,
) -> None:
    load_app(API_LOG_FORMAT=log_format)

    logging.getLogger("api").warning(
        "Download request %s", HOSTILE, extra={"domain": HOSTILE}
    )

    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert "forged entry" in out
