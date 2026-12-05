import json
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


def test_json_log_carries_every_extra_field(
    load_app: Callable[..., ModuleType], capsys: pytest.CaptureFixture[str]
) -> None:
    load_app(API_LOG_FORMAT="json")

    logging.getLogger("api").info(
        "Files downloaded", extra={"domain": "gofile.io", "count": 3, "bytes": 10}
    )

    entry = json.loads(capsys.readouterr().out)
    assert entry["message"] == "Files downloaded"
    assert (entry["domain"], entry["count"], entry["bytes"]) == ("gofile.io", 3, 10)
    assert "args" not in entry
