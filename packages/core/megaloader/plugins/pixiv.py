import logging
import os
import re

from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from megaloader.error_policy import raise_extraction_error
from megaloader.fetcher import Cookie, Fetcher, Request, SessionConfig
from megaloader.item import DownloadItem
from megaloader.plugin import BasePlugin


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Artwork:
    artwork_id: str


@dataclass(frozen=True)
class User:
    user_id: str


Target = Artwork | User


def parse_target(url: str) -> Target:
    """Classify a Pixiv URL as a single artwork or a user gallery."""
    if match := re.search(r"artworks/(\d+)", url):
        return Artwork(match.group(1))

    if match := re.search(r"users/(\d+)|member\.php\?id=(\d+)", url):
        return User(match.group(1) or match.group(2))

    msg = "Invalid Pixiv URL"
    raise ValueError(msg)


class Pixiv(BasePlugin):
    """Extract artworks from Pixiv."""

    name = "pixiv"
    domains = ("pixiv.net",)

    SITE_BASE = "https://www.pixiv.net"

    def __init__(self, url: str, **options: Any) -> None:
        super().__init__(url, **options)
        self.target = parse_target(self.url)

    def session_config(self) -> SessionConfig:
        cookies: tuple[Cookie, ...] = ()
        session_id = self.options.get("session_id") or os.getenv("PIXIV_PHPSESSID")
        if session_id:
            cookies = (Cookie("PHPSESSID", session_id, ".pixiv.net"),)
            logger.debug("Using Pixiv session authentication")

        return SessionConfig(headers={"Referer": f"{self.SITE_BASE}/"}, cookies=cookies)

    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        if isinstance(self.target, Artwork):
            yield from self._extract_requested_artwork(fetch, self.target.artwork_id)
        else:
            yield from self._extract_user(fetch, self.target.user_id)

    def _api_request(
        self, fetch: Fetcher, endpoint: str, params: dict[str, Any] | None = None
    ) -> Any:
        request_url = f"{self.SITE_BASE}/ajax{endpoint}"
        response = fetch(Request(request_url, params=params))
        data = response.json()

        if data.get("error"):
            msg = data.get("message") or "Pixiv API returned an error"
            raise_extraction_error(
                msg,
                source="pixiv",
                url=request_url,
                provider_status=str(data.get("error")),
            )

        return data.get("body")

    def _image_url(self, value: Any) -> str | None:
        """Return an image URL field, None when absent, or raise when not a string."""
        if not value:
            return None
        if not isinstance(value, str):
            raise_extraction_error(
                f"Pixiv returned a non-string image URL: {value!r}",
                source=self.source,
                url=self.url,
                category="protocol",
            )
        return value

    def _extract_requested_artwork(
        self, fetch: Fetcher, artwork_id: str
    ) -> Generator[DownloadItem, None, None]:
        """Yield one artwork the caller asked for by URL.

        An unavailable artwork is a failure here. Inside a user gallery it is
        skipped instead (see _extract_artwork), so one deleted or restricted
        work does not abort the whole gallery.
        """
        items = list(self._extract_artwork(fetch, artwork_id))
        if not items:
            raise_extraction_error(
                f"Artwork {artwork_id} exposes no original image",
                source=self.source,
                url=self.url,
                category="protocol",
            )

        yield from items

    def _extract_artwork(
        self,
        fetch: Fetcher,
        artwork_id: str,
        collection_name: str | None = None,
    ) -> Generator[DownloadItem, None, None]:
        pages = self._api_request(fetch, f"/illust/{artwork_id}/pages")

        info: Any = None

        if not pages:
            info = self._api_request(fetch, f"/illust/{artwork_id}")
            if info and (url := self._image_url(info.get("urls", {}).get("original"))):
                pages = [{"urls": {"original": url}}]
            else:
                return

        if not collection_name:
            info = info or self._api_request(fetch, f"/illust/{artwork_id}")
            username = info.get("userName", "unknown") if info else "artwork"
            collection_name = f"{username}_{artwork_id}"

        for page_num, page in enumerate(pages):
            url = self._image_url(page.get("urls", {}).get("original"))
            if not url:
                continue

            ext = Path(url).suffix
            filename = f"{artwork_id}_p{page_num}{ext}"

            yield DownloadItem(
                download_url=url,
                filename=filename,
                collection_name=collection_name,
                headers={"Referer": f"{self.SITE_BASE}/artworks/{artwork_id}"},
            )

    def _work_ids(self, all_works: dict[str, Any], kind: str) -> list[str]:
        """Return the work ids under kind, which Pixiv sends as [] when it is empty."""
        works = all_works.get(kind) or {}
        if not isinstance(works, dict):
            raise_extraction_error(
                f"Pixiv returned {kind} as {type(works).__name__}, expected an object",
                source=self.source,
                url=self.url,
                category="protocol",
            )
        return list(works)

    def _extract_user(
        self, fetch: Fetcher, user_id: str
    ) -> Generator[DownloadItem, None, None]:
        profile = self._api_request(fetch, f"/user/{user_id}", params={"full": 1})
        if not profile:
            return

        username = profile.get("name", user_id)
        collection_name = f"{user_id}_{username}"

        if avatar_url := self._image_url(profile.get("imageBig")):
            yield DownloadItem(
                download_url=avatar_url,
                filename=f"avatar{Path(avatar_url).suffix}",
                collection_name=collection_name,
            )

        if (bg := profile.get("background")) and (
            bg_url := self._image_url(bg.get("url"))
        ):
            yield DownloadItem(
                download_url=bg_url,
                filename=f"cover{Path(bg_url).suffix}",
                collection_name=collection_name,
            )

        all_works = self._api_request(fetch, f"/user/{user_id}/profile/all") or {}
        work_ids = [
            *self._work_ids(all_works, "illusts"),
            *self._work_ids(all_works, "manga"),
        ]

        for work_id in work_ids:
            items = list(self._extract_artwork(fetch, work_id, collection_name))
            if not items:
                # Deliberate: a gallery must survive one unavailable work.
                logger.warning("Skipping artwork %s: no original image", work_id)
            yield from items
