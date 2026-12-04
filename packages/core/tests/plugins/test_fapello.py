import pytest

from megaloader import extract
from syrupy.assertion import SnapshotAssertion

from tests.plugins.normalize import normalize_items
from tests.test_urls import FAPELLO_URLS


@pytest.mark.vcr
def test_fapello_model(snapshot: SnapshotAssertion) -> None:
    items = list(extract(FAPELLO_URLS["model"]))

    # The model keeps posting, and the feed runs newest first. The oldest
    # posts are the part of the feed that stays put between drift runs.
    assert len(items) > 24
    assert normalize_items(items[-24:]) == snapshot
