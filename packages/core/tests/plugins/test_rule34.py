import os

import pytest

from megaloader import extract
from syrupy.assertion import SnapshotAssertion

from tests.plugins.normalize import normalize_items
from tests.test_urls import RULE34_URLS


@pytest.fixture
def credentials() -> dict[str, str]:
    """Real credentials when recording; placeholders replay, since vcr redacts them."""
    return {
        "api_key": os.getenv("RULE34_API_KEY") or "replay",
        "user_id": os.getenv("RULE34_USER_ID") or "replay",
    }


@pytest.mark.vcr
def test_rule34_tags(snapshot: SnapshotAssertion, credentials: dict[str, str]) -> None:
    items = list(extract(RULE34_URLS["tags"], **credentials))

    assert items
    assert normalize_items(items) == snapshot


@pytest.mark.vcr
def test_rule34_single_post(
    snapshot: SnapshotAssertion, credentials: dict[str, str]
) -> None:
    items = list(extract(RULE34_URLS["single_post"], **credentials))

    assert len(items) == 1
    assert normalize_items(items) == snapshot
