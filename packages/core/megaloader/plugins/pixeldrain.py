import logging
import re

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from megaloader.error_policy import raise_extraction_error
from megaloader.fetcher import Fetcher, Request
from megaloader.item import DownloadItem
from megaloader.plugin import BasePlugin


logger = logging.getLogger(__name__)

API_BASE = "https://pixeldrain.com/api"

_PATH_RE = re.compile(r"^/(l|u)/([\w-]+)")


@dataclass(frozen=True)
class FileList:
    list_id: str


@dataclass(frozen=True)
class File:
    file_id: str


def parse_target(url: str) -> FileList | File | None:
    """Classify a Pixeldrain URL as a list, a single file, or unsupported."""
    match = _PATH_RE.match(urlparse(url).path)
    if not match:
        return None
    kind, content_id = match.groups()
    return FileList(content_id) if kind == "l" else File(content_id)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def item_from_file_info(
    info: Any, api_url: str, collection_name: str | None
) -> DownloadItem:
    """Build one item from a file info object, which must carry id and name."""
    if not (
        isinstance(info, dict)
        and _is_text(info.get("id"))
        and _is_text(info.get("name"))
    ):
        raise_extraction_error(
            "File info needs a non-empty string id and name",
            source="pixeldrain",
            url=api_url,
            category="protocol",
        )

    size = info.get("size")
    return DownloadItem(
        download_url=f"{API_BASE}/file/{info['id']}",
        filename=info["name"],
        collection_name=collection_name,
        source_id=info["id"],
        size_bytes=size if isinstance(size, int) else None,
    )


def items_from_list(payload: Any, api_url: str) -> list[DownloadItem]:
    """Build items from a list response, with the list title as collection name."""
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, list):
        raise_extraction_error(
            "List response carries no files array",
            source="pixeldrain",
            url=api_url,
            category="protocol",
        )

    title = payload.get("title")
    collection_name = title if _is_text(title) else None
    return [item_from_file_info(info, api_url, collection_name) for info in files]


class PixelDrain(BasePlugin):
    """Extract files from Pixeldrain lists and individual files."""

    name = "pixeldrain"
    domains = ("pixeldrain.com",)

    def __init__(self, url: str, **options: Any) -> None:
        super().__init__(url, **options)
        target = parse_target(self.url)
        if target is None:
            msg = f"Unrecognized Pixeldrain URL, expected /l/ or /u/: {self.url}"
            raise ValueError(msg)
        self.target = target

    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        if isinstance(self.target, FileList):
            api_url = f"{API_BASE}/list/{self.target.list_id}"
            logger.debug("Reading list %s", self.target.list_id)
            yield from items_from_list(fetch(Request(api_url)).json(), api_url)
        else:
            api_url = f"{API_BASE}/file/{self.target.file_id}/info"
            logger.debug("Reading file %s", self.target.file_id)
            yield item_from_file_info(fetch(Request(api_url)).json(), api_url, None)
