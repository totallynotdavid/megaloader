import re

from urllib.parse import urlsplit, urlunsplit

from megaloader.item import DownloadItem


# KVS sites (Thothub) sign downloads as /get_file/<server>/<hash>/<id path>.
# The server and hash change between requests; the id path names the asset.
_SIGNED_GET_FILE = re.compile(r"^/get_file/[^/]+/[^/]+/")


def _stable_url(url: str) -> str:
    """
    Drop the per-request parts of a URL for snapshotting.

    Plugins encode asset identity in the path; the query and the KVS signed
    prefix carry CDN signatures that churn on every re-record. Removing them
    keeps snapshots stable while still asserting the resolved asset.
    """
    parts = urlsplit(url)
    path = _SIGNED_GET_FILE.sub("/get_file/.../", parts.path)
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _mask_cookie(headers: dict[str, str]) -> dict[str, str]:
    """Keep the cookie names and hide their values, which are per-session tokens."""
    if "Cookie" not in headers:
        return headers
    names = [part.split("=", 1)[0] for part in headers["Cookie"].split("; ")]
    return {**headers, "Cookie": "; ".join(f"{name}=..." for name in names)}


def normalize_items(items: list[DownloadItem]) -> list[dict[str, object]]:
    """Render extracted items into a stable, snapshot-friendly shape."""
    return [
        {
            "download_url": _stable_url(item.download_url),
            "filename": item.filename,
            "collection_name": item.collection_name,
            "source_id": item.source_id,
            "headers": _mask_cookie(item.headers),
            "size_bytes": item.size_bytes,
        }
        for item in items
    ]
