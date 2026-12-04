import logging
import os
import xml.etree.ElementTree as ET

from collections.abc import Generator, Mapping
from typing import Any
from urllib.parse import parse_qs, urlparse

from megaloader.error_policy import raise_extraction_error
from megaloader.fetcher import Fetcher, Request
from megaloader.filenames import filename_from_url
from megaloader.item import DownloadItem
from megaloader.plugin import BasePlugin


logger = logging.getLogger(__name__)

# The site answers every HTML page with a CAPTCHA, so the API is the only
# working path, and it refuses requests without an account's key and user id.
API_URL = "https://api.rule34.xxx/index.php"
PAGE_SIZE = 1000
_CREDENTIALS_PAGE = "https://rule34.xxx/index.php?page=account&s=options"


def parse_query(url: str) -> tuple[str | None, list[str]]:
    """Return (post_id, tags) from a Rule34 listing or post URL query string."""
    query = parse_qs(urlparse(url).query)
    post_id = query.get("id", [None])[0]
    tags = query.get("tags", [""])[0].split()
    return post_id, tags


def parse_api_posts(xml: bytes, url: str) -> list[ET.Element]:
    """Parse one API page into <post> elements.

    The API reports a refused request as an XML <error> element with status
    200, and an outage or rate limit as a non-XML body.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        raise_extraction_error(
            "Rule34 API returned a non-XML body",
            source="rule34",
            url=url,
            category="protocol",
        )

    if root.tag == "error":
        raise_extraction_error(
            f"Rule34 API refused the request: {(root.text or '').strip()}",
            source="rule34",
            url=url,
            category="auth",
        )

    return list(root.iter("post"))


def build_item(post: ET.Element, collection_name: str) -> DownloadItem | None:
    url = post.get("file_url")
    if not url:
        return None
    url = f"https:{url}" if url.startswith("//") else url

    return DownloadItem(
        download_url=url,
        filename=filename_from_url(url),
        collection_name=collection_name,
        source_id=post.get("id"),
    )


class Rule34(BasePlugin):
    """Extract posts from Rule34 through its API."""

    name = "rule34"
    domains = ("rule34.xxx",)

    def __init__(self, url: str, **options: Any) -> None:
        super().__init__(url, **options)
        self.post_id, self.tags = parse_query(url)

        if not self.post_id and not self.tags:
            msg = "URL must contain 'id' or 'tags' parameter"
            raise ValueError(msg)

        self.api_key = self.options.get("api_key") or os.getenv("RULE34_API_KEY")
        self.user_id = self.options.get("user_id") or os.getenv("RULE34_USER_ID")

    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        if not (self.api_key and self.user_id):
            raise_extraction_error(
                "Rule34 needs API credentials: pass api_key and user_id, or set "
                f"RULE34_API_KEY and RULE34_USER_ID from {_CREDENTIALS_PAGE}",
                source=self.source,
                url=self.url,
                category="auth",
            )

        if self.post_id:
            posts = self._fetch_page(fetch, {"id": self.post_id})
            yield from self._items(posts, f"post_{self.post_id}")
            return

        collection_name = "_".join(sorted(self.tags))
        page = 0
        while True:
            filters = {"tags": " ".join(self.tags), "pid": page, "limit": PAGE_SIZE}
            posts = self._fetch_page(fetch, filters)
            yield from self._items(posts, collection_name)
            if len(posts) < PAGE_SIZE:
                return
            page += 1

    def _fetch_page(
        self, fetch: Fetcher, filters: Mapping[str, Any]
    ) -> list[ET.Element]:
        params = {
            "page": "dapi",
            "s": "post",
            "q": "index",
            **filters,
            "api_key": self.api_key,
            "user_id": self.user_id,
        }
        response = fetch(Request(API_URL, params=params))
        return parse_api_posts(response.content, API_URL)

    def _items(
        self, posts: list[ET.Element], collection_name: str
    ) -> Generator[DownloadItem, None, None]:
        for post in posts:
            if item := build_item(post, collection_name):
                yield item
