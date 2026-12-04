import html
import logging
import re

from collections.abc import Generator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urljoin, urlparse

from megaloader.error_policy import raise_extraction_error
from megaloader.fetcher import Fetcher, Request
from megaloader.item import DownloadItem
from megaloader.plugin import BasePlugin


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Album:
    url: str


@dataclass(frozen=True)
class File:
    url: str


Target = Album | File | None


def parse_target(url: str) -> Target:
    """Classify a Bunkr URL as an album, a single file, or unsupported."""
    path = urlparse(url).path
    if path.startswith("/a/"):
        return Album(url)
    if path.startswith("/f/"):
        return File(url)
    return None


def parse_album_links(page: str, base_url: str) -> list[str]:
    """Return absolute, de-duplicated file URLs from an album page, in page order.

    Skips templating placeholders (file.slug, "+") left in the server-rendered
    markup.
    """
    links: list[str] = []
    seen: set[str] = set()
    for href in re.findall(r'href="(/f/[^"]+)"', page):
        if "file.slug" in href or "+" in href:
            continue
        file_url = urljoin(base_url, href)
        if file_url not in seen:
            seen.add(file_url)
            links.append(file_url)
    return links


def parse_download_page_url(page: str, file_url: str) -> str:
    """Find the download-button target on a Bunkr file page."""
    match = re.search(
        r'<a[^>]+class="[^"]*btn-main[^"]*"[^>]+href="([^"]+)"[^>]*>Download</a>',
        page,
    )
    if not match:
        raise_extraction_error(
            f"No download button found: {file_url}",
            source="bunkr",
            url=file_url,
            category="protocol",
        )
    return urljoin(file_url, str(match.group(1)))


def parse_file_id(download_page_url: str, source_url: str) -> str:
    """Pull the opaque file id out of a Bunkr download-page URL."""
    match = re.search(r"/file/(\w+)", download_page_url)
    if not match:
        raise_extraction_error(
            f"Could not extract file ID from: {download_page_url}",
            source="bunkr",
            url=source_url,
            category="protocol",
        )
    return str(match.group(1))


def parse_filename(page: str) -> str | None:
    """Read the display filename from a file page's metadata, if present."""
    if match := re.search(r'<meta property="og:title" content="([^"]+)"', page):
        return html.unescape(match.group(1)).strip()
    if match := re.search(r'var ogname\s*=\s*"([^"]+)"', page):
        return html.unescape(match.group(1)).strip()
    return None


def _string_fields(payload: Any, fields: tuple[str, ...], api_url: str) -> list[str]:
    """Return the named non-empty string fields of a JSON object, in order."""
    if not isinstance(payload, dict) or not all(
        isinstance(payload.get(f), str) and payload[f] for f in fields
    ):
        raise_extraction_error(
            f"Unexpected API response: expected {', '.join(fields)}",
            source="bunkr",
            url=api_url,
            category="protocol",
        )
    return [payload[f] for f in fields]


def parse_media(payload: Any, api_url: str) -> tuple[str, str, str | None]:
    """Read the CDN host, the storage path and the uploaded filename.

    The download page's API answers {"mediafiles", "path", "original"}.
    """
    host, path = _string_fields(payload, ("mediafiles", "path"), api_url)
    if not host.startswith(("http://", "https://")) or not path.startswith("/"):
        raise_extraction_error(
            "API response holds no CDN URL",
            source="bunkr",
            url=api_url,
            category="protocol",
        )
    original = payload.get("original")
    return host, path, original if isinstance(original, str) and original else None


def signed_url(
    host: str, path: str, filename: str, signature: Any, sign_url: str
) -> str:
    """Build the CDN URL the sign service authorises; the CDN refuses it unsigned."""
    if not isinstance(signature, dict) or not isinstance(signature.get("ex"), int):
        raise_extraction_error(
            "Unexpected sign response: expected token and ex",
            source="bunkr",
            url=sign_url,
            category="protocol",
        )
    (token,) = _string_fields(signature, ("token",), sign_url)
    query = urlencode({"n": filename, "token": token, "ex": signature["ex"]})
    return f"{host}{path}?{query}"


class Bunkr(BasePlugin):
    """Extract files from Bunkr albums and individual file pages."""

    name = "bunkr"
    # Bunkr moves between TLDs; dead ones stay so old links still resolve here.
    domains = (
        "bunkr.ac",
        "bunkr.ax",
        "bunkr.black",
        "bunkr.ci",
        "bunkr.cr",
        "bunkr.fi",
        "bunkr.is",
        "bunkr.la",
        "bunkr.media",
        "bunkr.ph",
        "bunkr.pk",
        "bunkr.ps",
        "bunkr.red",
        "bunkr.ru",
        "bunkr.si",
        "bunkr.site",
        "bunkr.sk",
        "bunkr.su",
        "bunkr.ws",
        "bunkrr.org",
        "bunkrrr.org",
        "bunkrrr.si",
    )

    # The download page's own origin serves the file API; this host signs for
    # every CDN node.
    MEDIA_API_PATH = "/api/_001_v2"
    SIGN_URL = "https://glb-apisign.cdn.cr/sign"

    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        target = parse_target(self.url)

        if target is None:
            msg = f"Unrecognized Bunkr URL, expected /a/ or /f/: {self.url}"
            raise ValueError(msg)

        if isinstance(target, Album):
            logger.debug("Processing album")
            yield from self._extract_album(fetch)
        else:
            logger.debug("Processing single file")
            yield from self._extract_file(fetch, target.url)

    def _extract_album(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        response = fetch(Request(self.url, allow_redirects=True))

        links = parse_album_links(response.text, response.url)
        if not links:
            logger.warning("No files found in album")
            return

        for file_url in links:
            yield from self._extract_file(fetch, file_url)

    def _extract_file(
        self, fetch: Fetcher, file_url: str
    ) -> Generator[DownloadItem, None, None]:
        response = fetch(Request(file_url))

        download_page_url = parse_download_page_url(response.text, file_url)
        file_id = parse_file_id(download_page_url, file_url)

        api_url = urljoin(download_page_url, self.MEDIA_API_PATH)
        media = fetch(Request(api_url, method="POST", json={"id": file_id}))
        host, path, original = parse_media(media.json(), api_url)
        filename = original or parse_filename(response.text) or f"bunkr_file_{file_id}"

        signature = fetch(Request(self.SIGN_URL, params={"path": path}))
        yield DownloadItem(
            download_url=signed_url(
                host, path, filename, signature.json(), self.SIGN_URL
            ),
            filename=filename,
            source_id=file_id,
        )
