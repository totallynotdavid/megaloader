import hashlib
import logging
import os
import re
import time

from collections.abc import Generator
from typing import Any

from megaloader.error_policy import raise_extraction_error
from megaloader.exceptions import ExtractionError
from megaloader.fetcher import Fetcher, Request, SessionConfig
from megaloader.item import DownloadItem
from megaloader.plugin import BasePlugin


logger = logging.getLogger(__name__)

_token_cache: dict[str, str] = {}

# gofile signs every /contents call with a website token: sha256 over the user
# agent, language, account token, a 4-hour time bucket, and a rotating salt that
# gofile ships (obfuscated) in https://gofile.io/js/wt.obf.js. The salt changes
# every few months. A stale salt makes /contents answer 401 error-notPremium;
# GOFILE_SALT overrides the built-in value until a release carries the new one.
# `mise run gofile:salt` compares BUILTIN_SALT with the live script.
BUILTIN_SALT = "12af056dacea0b"
_TIME_BUCKET_SECONDS = 14400
_BROWSER_LANG = "en-US"
# The website token hashes this exact user agent, so the request must send the
# same string. session_config() pins it on the session for that reason.
_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# Gofile API statuses other than "ok", by error category.
_CATEGORY_BY_STATUS = {
    "error-ratelimit": "rate_limit",
    "error-notpremium": "access",
    "error-notfound": "access",
    "error-passwordrequired": "access",
}


def parse_content_id(url: str) -> str:
    match = re.search(r"gofile\.io/(?:d|f)/([\w-]+)", url)
    if not match:
        msg = f"Invalid Gofile URL: {url}"
        raise ValueError(msg)
    return match.group(1)


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def hash_password(password: str | None) -> str | None:
    if password:
        return hashlib.sha256(password.encode()).hexdigest()
    return None


def website_token(api_token: str) -> str:
    """Recreate gofile's wt.obf.js signature for the current 4-hour bucket."""
    bucket = int(time.time() // _TIME_BUCKET_SECONDS)
    salt = os.getenv("GOFILE_SALT") or BUILTIN_SALT
    raw = f"{_USER_AGENT}::{_BROWSER_LANG}::{api_token}::{bucket}::{salt}"
    return hashlib.sha256(raw.encode()).hexdigest()


def raise_for_status(
    source: str, url: str, status: str, *, message: str | None = None
) -> None:
    """Raise an ExtractionError for a Gofile API status other than "ok"."""
    if status == "ok":
        return

    detail = f"{source} API error: {status}"
    if message:
        detail = f"{detail} ({message})"
    raise_extraction_error(
        detail,
        source=source,
        url=url,
        provider_status=status,
        category=_CATEGORY_BY_STATUS.get(status.lower(), "unknown"),
    )


class Gofile(BasePlugin):
    """Extract files from Gofile folders."""

    name = "gofile"
    domains = ("gofile.io",)

    API_BASE = "https://api.gofile.io"

    def __init__(self, url: str, **options: Any) -> None:
        super().__init__(url, **options)
        self.content_id = parse_content_id(url)
        self.password_hash = hash_password(self.options.get("password"))

    def session_config(self) -> SessionConfig:
        return SessionConfig(headers={"User-Agent": _USER_AGENT})

    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        api_token = self._get_api_token(fetch)

        api_url = f"{self.API_BASE}/contents/{self.content_id}"
        params: dict[str, str] = {
            "contentFilter": "",
            "sortField": "name",
            "sortDirection": "1",
            "pageSize": "1000",
            "page": "1",
        }

        if self.password_hash:
            params["password"] = self.password_hash
            logger.debug("Using password protection")

        request = Request(
            api_url,
            params=params,
            headers={
                "Authorization": f"Bearer {api_token}",
                "X-Website-Token": website_token(api_token),
                "X-BL": _BROWSER_LANG,
                "Origin": "https://gofile.io",
                "Referer": "https://gofile.io/",
            },
        )
        try:
            response = fetch(request)
        except ExtractionError as e:
            if e.http_status != 401:
                raise
            raise_extraction_error(
                f"{e.detail}: gofile rejected the website token. Its salt has "
                "likely rotated; set GOFILE_SALT to the value in "
                "https://gofile.io/js/wt.obf.js, or check GOFILE_TOKEN",
                source=self.source,
                url=api_url,
                http_status=401,
                cause=e,
            )

        data = self._require_mapping(response.json(), "response", api_url)
        content = data.get("data")
        raise_for_status(
            self.source,
            api_url,
            data.get("status", "unknown"),
            message=content.get("message") if isinstance(content, dict) else None,
        )

        content = self._require_mapping(content, "data", api_url)
        collection_name = content.get("name", self.content_id)
        files = self._require_mapping(content.get("children"), "children", api_url)

        if not files:
            logger.warning("No files found (password may be required)")
            return

        for entry in files.values():
            file_data = self._require_mapping(entry, "file entry", api_url)
            if not _is_text(file_data.get("type")):
                raise_extraction_error(
                    "File entry needs a non-empty string type",
                    source=self.source,
                    url=api_url,
                    category="protocol",
                )

            if file_data["type"] != "file":
                continue

            invalid = [
                k for k in ("link", "name", "id") if not _is_text(file_data.get(k))
            ]
            if invalid:
                raise_extraction_error(
                    f"File entry needs a non-empty string {', '.join(invalid)}",
                    source=self.source,
                    url=api_url,
                    category="protocol",
                )

            yield DownloadItem(
                download_url=file_data["link"],
                filename=file_data["name"],
                source_id=file_data["id"],
                collection_name=collection_name,
                size_bytes=file_data.get("size"),
                # The file servers answer the site's HTML page, with status
                # 200, to a download without the account cookie.
                headers={"Cookie": f"accountToken={api_token}"},
            )

    def _require_mapping(self, value: Any, what: str, api_url: str) -> dict[str, Any]:
        """Require a JSON object and raise a protocol error for other values."""
        if not isinstance(value, dict):
            raise_extraction_error(
                f"Unexpected {what} in Gofile API response: expected an object",
                source=self.source,
                url=api_url,
                category="protocol",
            )
        return value

    def _get_api_token(self, fetch: Fetcher) -> str:
        """Return caller-provided token, cached guest token, or create a new guest account."""
        token = self.options.get("token") or os.getenv("GOFILE_TOKEN")
        if token:
            return str(token)

        if cached := _token_cache.get("gofile"):
            return cached

        accounts_url = f"{self.API_BASE}/accounts"
        response = fetch(Request(accounts_url, method="POST"))
        data = self._require_mapping(response.json(), "response", accounts_url)

        raise_for_status(self.source, accounts_url, data.get("status", "unknown"))

        account = self._require_mapping(data.get("data", {}), "data", accounts_url)
        api_token = account.get("token")
        if not _is_text(api_token):
            raise_extraction_error(
                "Guest account response carries no token",
                source=self.source,
                url=accounts_url,
                category="protocol",
            )

        _token_cache["gofile"] = str(api_token)
        return str(api_token)
