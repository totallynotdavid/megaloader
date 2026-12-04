import hashlib
import importlib.util

from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

import pytest

from megaloader.item import DownloadItem


SCRIPT = Path(__file__).resolve().parents[1] / "fixtures.py"


def load_fixtures() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fixtures", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixtures = load_fixtures()


@pytest.fixture
def sample_dir(tmp_path: Path) -> Path:
    for album, sizes in {"images": (3, 5), "videos": (7,)}.items():
        (tmp_path / album).mkdir()
        for n, size in enumerate(sizes):
            (tmp_path / album / f"{n}.bin").write_bytes(b"x" * size)
    return tmp_path


def served(sizes: dict[str, list[int]]):  # type: ignore[no-untyped-def]
    """An extractor and a downloader that serve items of the given sizes per URL."""

    def extractor(url: str) -> list[DownloadItem]:
        return [
            DownloadItem(download_url=f"{url}/{n}", filename=f"{n}.bin")
            for n in range(len(sizes[url]))
        ]

    def downloader(item: DownloadItem) -> int:
        url, n = item.download_url.rsplit("/", 1)
        return sizes[url][int(n)]

    return extractor, downloader


@pytest.mark.unit
def test_ping_accepts_uploads_that_match_the_samples(sample_dir: Path) -> None:
    manifest = {"host": {"images": "i", "videos": "v", "single_file": "s"}}
    extractor, downloader = served({"i": [5, 3], "v": [7], "s": [5]})

    results = fixtures.ping(manifest, sample_dir, extractor, downloader)

    assert [(r.key, r.problem, r.files, r.size) for r in results] == [
        ("images", None, 2, 8),
        ("videos", None, 1, 7),
        ("single_file", None, 1, 5),
    ]


@pytest.mark.unit
def test_ping_reports_a_truncated_download(sample_dir: Path) -> None:
    extractor, downloader = served({"i": [3, 2]})

    (result,) = fixtures.ping(
        {"host": {"images": "i"}}, sample_dir, extractor, downloader
    )

    assert result.problem == "sizes differ from images/: missing [5], unexpected [2]"


@pytest.mark.unit
def test_ping_reports_a_deleted_upload(sample_dir: Path) -> None:
    def gone(url: str) -> list[DownloadItem]:
        raise RuntimeError(f"404: {url}")

    (result,) = fixtures.ping({"host": {"videos": "v"}}, sample_dir, gone, len)

    assert result.problem == "RuntimeError: 404: v"
    assert fixtures.report([result]) == "FAIL host videos v: RuntimeError: 404: v"


NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def pixeldrain_record(
    content: bytes, last_view: str = "2026-12-04T09:57:53.87Z"
) -> dict[str, object]:
    return {
        "hash_sha256": hashlib.sha256(content).hexdigest(),
        "size": len(content),
        "date_last_view": last_view,
    }


def no_extract(url: str) -> list[DownloadItem]:
    raise AssertionError(f"extracted {url}")


@pytest.mark.unit
def test_ping_checks_pixeldrain_without_downloading(sample_dir: Path) -> None:
    records = {
        "l": [pixeldrain_record(b"x" * 5), pixeldrain_record(b"x" * 3)],
        "u": [pixeldrain_record(b"x" * 3)],
    }

    results = fixtures.ping(
        {"pixeldrain": {"images": "l", "single_file": "u"}},
        sample_dir,
        extractor=no_extract,
        lister=records.__getitem__,
        now=NOW,
    )

    assert [(r.key, r.problem, r.files, r.size) for r in results] == [
        ("images", None, 2, 8),
        ("single_file", None, 1, 3),
    ]


@pytest.mark.unit
def test_ping_reports_a_replaced_pixeldrain_file(sample_dir: Path) -> None:
    records = {"v": [pixeldrain_record(b"y" * 7)]}

    (result,) = fixtures.ping(
        {"pixeldrain": {"videos": "v"}},
        sample_dir,
        lister=records.__getitem__,
        now=NOW,
    )

    assert result.problem is not None
    assert result.problem.startswith("hashes differ from videos/")


@pytest.mark.unit
def test_ping_warns_two_weeks_before_pixeldrain_deletes_the_files(
    sample_dir: Path,
) -> None:
    records = {"v": [pixeldrain_record(b"x" * 7, "2026-10-18T08:00:00.1Z")]}

    (result,) = fixtures.ping(
        {"pixeldrain": {"videos": "v"}},
        sample_dir,
        lister=records.__getitem__,
        now=NOW,
    )

    assert result.problem == (
        "Pixeldrain deletes these files on 2026-12-17; upload them again"
    )
