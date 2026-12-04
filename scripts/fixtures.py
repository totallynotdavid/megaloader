"""Keep the sample uploads downloadable, and publish them again when a host loses them.

`ping` checks every link in packages/core/sample/uploads.json. For most hosts
it extracts the link and downloads each item in full: Gofile deletes free
content that is not downloaded, and the byte counts must match the local sample
files, so the check also proves the extracted links work.

Pixeldrain is checked through its API and never downloaded. It marks a file
as hotlinked once it has 3 times more downloads than page views, and no
automated client registers a view, so a weekly download would lock the samples.
Without downloads nothing resets the expiry timer, which the API reports as
`date_last_view`: a free account's file is deleted 60 days after it. The ping
compares each file's SHA-256 with the samples and fails when fewer than 14 days
are left, which leaves two weekly runs to upload the samples again.

`upload` publishes the sample albums to Pixeldrain, Gofile or Cyberdrop and
rewrites that host's links in the manifest. Bunkr accepts uploads only through
its dashboard, so it has no uploader.
"""

import argparse
import hashlib
import json
import os
import sys

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlparse
from uuid import uuid4

import requests

from megaloader import extract
from megaloader.fetcher import DEFAULT_HEADERS
from megaloader.item import DownloadItem


ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "packages" / "core" / "sample"
MANIFEST = SAMPLE_DIR / "uploads.json"
ALBUMS = ("images", "videos")
SINGLE_FILE = "single_file"
TIMEOUT = 60

PIXELDRAIN_API = "https://pixeldrain.com/api"
GOFILE_API = "https://api.gofile.io"
GOFILE_UPLOAD = "https://upload.gofile.io/uploadfile"
CYBERDROP = "https://cyberdrop.cr"
CYBERDROP_CHUNK = 5_000_000  # chunkSize from https://cyberdrop.cr/api/check

Extractor = Callable[[str], Iterable[DownloadItem]]
Downloader = Callable[[DownloadItem], int]
PixeldrainLister = Callable[[str], list[dict[str, Any]]]
Measured = TypeVar("Measured", int, str)

PIXELDRAIN_EXPIRY = timedelta(days=60)  # free accounts, pixeldrain.com/about
EXPIRY_NOTICE = timedelta(days=14)


@dataclass(frozen=True)
class Result:
    host: str
    key: str
    url: str
    problem: str | None
    files: int = 0
    size: int = 0


def album_files(sample_dir: Path, album: str) -> list[Path]:
    return sorted(p for p in (sample_dir / album).iterdir() if p.is_file())


def file_size(path: Path) -> int:
    return path.stat().st_size


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_problem(
    found: list[Measured],
    key: str,
    sample_dir: Path,
    measure: Callable[[Path], Measured],
    what: str,
) -> str | None:
    """Compare what a host serves with the sample files the manifest key names.

    An album must match its folder file for file. A single file must match one
    file of the first album, which is where it was uploaded from.
    """
    if key == SINGLE_FILE:
        allowed = {measure(p) for p in album_files(sample_dir, ALBUMS[0])}
        if len(found) != 1:
            return f"expected 1 file, got {len(found)}"
        if found[0] not in allowed:
            return f"{what} {found[0]} matches no file in {ALBUMS[0]}/"
        return None

    expected = Counter(measure(p) for p in album_files(sample_dir, key))
    got = Counter(found)
    if got == expected:
        return None
    missing = sorted((expected - got).elements())
    unexpected = sorted((got - expected).elements())
    return f"{what} differ from {key}/: missing {missing}, unexpected {unexpected}"


def download(item: DownloadItem) -> int:
    """Download the whole item and return its byte count."""
    headers = {**DEFAULT_HEADERS, **item.headers}
    with requests.get(
        item.download_url, headers=headers, stream=True, timeout=TIMEOUT
    ) as response:
        response.raise_for_status()
        return sum(len(chunk) for chunk in response.iter_content(chunk_size=65536))


def check(
    host: str,
    key: str,
    url: str,
    sample_dir: Path,
    extractor: Extractor,
    downloader: Downloader,
) -> Result:
    try:
        items = list(extractor(url))
        sizes = [downloader(item) for item in items]
    except Exception as e:  # every failure is a finding to report
        return Result(host, key, url, f"{type(e).__name__}: {e}")
    problem = content_problem(sizes, key, sample_dir, file_size, "sizes")
    return Result(host, key, url, problem, len(sizes), sum(sizes))


def pixeldrain_files(url: str) -> list[dict[str, Any]]:
    """Read the file records behind a Pixeldrain /l/ or /u/ link from its API."""
    kind, file_id = urlparse(url).path.strip("/").split("/")[:2]
    if kind == "l":
        listing = requests.get(f"{PIXELDRAIN_API}/list/{file_id}", timeout=TIMEOUT)
        return list(_json(listing)["files"])
    info = requests.get(f"{PIXELDRAIN_API}/file/{file_id}/info", timeout=TIMEOUT)
    return [_json(info)]


def pixeldrain_time(value: str) -> datetime:
    # Pixeldrain trims trailing zeros from the fraction ("53.87Z"), which
    # datetime.fromisoformat rejects before Python 3.11.
    return datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S").replace(
        tzinfo=timezone.utc
    )


def check_pixeldrain(
    key: str, url: str, sample_dir: Path, lister: PixeldrainLister, now: datetime
) -> Result:
    try:
        files = lister(url)
    except Exception as e:  # every failure is a finding to report
        return Result("pixeldrain", key, url, f"{type(e).__name__}: {e}")
    hashes = [f["hash_sha256"] for f in files]
    problem = content_problem(hashes, key, sample_dir, sha256, "hashes")
    if problem is None and files:
        oldest = min(pixeldrain_time(f["date_last_view"]) for f in files)
        expires = oldest + PIXELDRAIN_EXPIRY
        if expires - now < EXPIRY_NOTICE:
            problem = f"Pixeldrain deletes these files on {expires:%Y-%m-%d}; upload them again"
    size = sum(int(f["size"]) for f in files)
    return Result("pixeldrain", key, url, problem, len(files), size)


def ping(
    manifest: dict[str, dict[str, str]],
    sample_dir: Path,
    extractor: Extractor = extract,
    downloader: Downloader = download,
    lister: PixeldrainLister = pixeldrain_files,
    now: datetime | None = None,
) -> list[Result]:
    now = now or datetime.now(timezone.utc)
    return [
        check_pixeldrain(key, url, sample_dir, lister, now)
        if host == "pixeldrain"
        else check(host, key, url, sample_dir, extractor, downloader)
        for host, links in manifest.items()
        for key, url in links.items()
    ]


def report(results: list[Result]) -> str:
    lines = []
    for r in results:
        if r.problem:
            lines.append(f"FAIL {r.host} {r.key} {r.url}: {r.problem}")
        else:
            lines.append(f"ok   {r.host} {r.key} {r.files} files, {r.size} bytes")
    return "\n".join(lines)


def _json(response: requests.Response) -> Any:
    response.raise_for_status()
    return response.json()


def upload_pixeldrain(api_key: str, sample_dir: Path) -> dict[str, str]:
    session = requests.Session()
    session.auth = ("", api_key)
    links: dict[str, str] = {}
    for album in ALBUMS:
        ids = []
        for path in album_files(sample_dir, album):
            with path.open("rb") as body:
                response = session.put(
                    f"{PIXELDRAIN_API}/file/{path.name}", data=body, timeout=TIMEOUT
                )
            ids.append(_json(response)["id"])
        listing = session.post(
            f"{PIXELDRAIN_API}/list",
            json={
                "title": album,
                "anonymous": False,
                "files": [{"id": i} for i in ids],
            },
            timeout=TIMEOUT,
        )
        links[album] = f"https://pixeldrain.com/l/{_json(listing)['id']}"
        if album == ALBUMS[0]:
            links[SINGLE_FILE] = f"https://pixeldrain.com/u/{ids[0]}"
    return links


def _gofile_ok(response: requests.Response) -> dict[str, Any]:
    body = _json(response)
    if body.get("status") != "ok":
        msg = f"gofile answered {body.get('status')}"
        raise RuntimeError(msg)
    data: dict[str, Any] = body["data"]
    return data


def upload_gofile(token: str | None, sample_dir: Path) -> dict[str, str]:
    """Upload each album into a new public folder named after it.

    Without a token, the first upload creates a guest account. Its token is
    printed, because only that token can manage the folders later.
    """
    links: dict[str, str] = {}
    for album in ALBUMS:
        folder_id: str | None = None
        for path in album_files(sample_dir, album):
            form = {"folderId": folder_id} if folder_id else {}
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            with path.open("rb") as body:
                data = _gofile_ok(
                    requests.post(
                        GOFILE_UPLOAD,
                        headers=headers,
                        data=form,
                        files={"file": (path.name, body)},
                        timeout=TIMEOUT,
                    )
                )
            if folder_id is None:
                folder_id = data["parentFolder"]
                links[album] = data["downloadPage"]
            if token is None:
                token = data["guestToken"]
                print(f"gofile guest token: {token}", file=sys.stderr)
        _gofile_ok(
            requests.put(
                f"{GOFILE_API}/contents/{folder_id}/update",
                headers={"Authorization": f"Bearer {token}"},
                json={"attribute": "name", "attributeValue": album},
                timeout=TIMEOUT,
            )
        )
    return links


def _cyberdrop_ok(response: requests.Response) -> dict[str, Any]:
    body: dict[str, Any] = _json(response)
    if not body.get("success"):
        msg = f"cyberdrop answered {body.get('description')}"
        raise RuntimeError(msg)
    return body


def _cyberdrop_album(session: requests.Session, name: str) -> tuple[int, str]:
    """Return the id and identifier of the account's album called name, creating it."""
    albums = _cyberdrop_ok(session.get(f"{CYBERDROP}/api/albums", timeout=TIMEOUT))
    for album in albums["albums"]:
        if album["name"] == name:
            return album["id"], album["identifier"]
    _cyberdrop_ok(
        session.post(
            f"{CYBERDROP}/api/albums",
            json={"name": name, "description": "", "download": True, "public": True},
            timeout=TIMEOUT,
        )
    )
    return _cyberdrop_album(session, name)


def _cyberdrop_file(
    session: requests.Session, node: str, path: Path, album_id: int
) -> str:
    """Upload one file, in chunks when it is larger than one chunk.

    The site refuses to finish a single-chunk upload, and takes a file larger
    than a chunk only in chunks. Each chunk keeps the real filename, because the
    site rejects a chunk whose name has no extension.
    """
    data = path.read_bytes()
    if len(data) <= CYBERDROP_CHUNK:
        body = _cyberdrop_ok(
            session.post(
                node,
                headers={"albumid": str(album_id)},
                files={"files[]": (path.name, data)},
                timeout=TIMEOUT,
            )
        )
        small_url: str = body["files"][0]["url"]
        return small_url

    uuid = str(uuid4())
    chunks = [
        data[i : i + CYBERDROP_CHUNK] for i in range(0, len(data), CYBERDROP_CHUNK)
    ]
    for index, chunk in enumerate(chunks):
        _cyberdrop_ok(
            session.post(
                node,
                data={
                    "dzuuid": uuid,
                    "dzchunkindex": index,
                    "dztotalfilesize": len(data),
                    "dzchunksize": CYBERDROP_CHUNK,
                    "dztotalchunkcount": len(chunks),
                    "dzchunkbyteoffset": index * CYBERDROP_CHUNK,
                },
                files={"files[]": (path.name, chunk)},
                timeout=TIMEOUT,
            )
        )
    body = _cyberdrop_ok(
        session.post(
            f"{node}/finishchunks",
            json={
                "files": [{"uuid": uuid, "original": path.name, "albumid": album_id}]
            },
            timeout=TIMEOUT,
        )
    )
    url: str = body["files"][0]["url"]
    return url


def upload_cyberdrop(token: str, sample_dir: Path) -> dict[str, str]:
    """Upload each album into the account's album of the same name.

    Reusing the albums keeps their links stable when the site deletes the
    files but not the albums.
    """
    session = requests.Session()
    session.headers["token"] = token
    node = _cyberdrop_ok(session.get(f"{CYBERDROP}/api/node", timeout=TIMEOUT))["url"]
    links: dict[str, str] = {}
    for album in ALBUMS:
        album_id, identifier = _cyberdrop_album(session, album)
        urls = [
            _cyberdrop_file(session, node, path, album_id)
            for path in album_files(sample_dir, album)
        ]
        links[album] = f"{CYBERDROP}/a/{identifier}"
        if album == ALBUMS[0]:
            links[SINGLE_FILE] = urls[0]
    return links


def upload(host: str, sample_dir: Path) -> dict[str, str]:
    if host == "cyberdrop":
        token = os.environ.get("CYBERDROP_TOKEN")
        if not token:
            msg = "set CYBERDROP_TOKEN from the dashboard; the site takes no guest uploads"
            raise SystemExit(msg)
        return upload_cyberdrop(token, sample_dir)
    if host == "pixeldrain":
        api_key = os.environ.get("PIXELDRAIN_API_KEY")
        if not api_key:
            msg = "set PIXELDRAIN_API_KEY; Pixeldrain refuses anonymous uploads"
            raise SystemExit(msg)
        return upload_pixeldrain(api_key, sample_dir)
    return upload_gofile(os.environ.get("GOFILE_TOKEN"), sample_dir)


def load_manifest(path: Path) -> dict[str, dict[str, str]]:
    manifest: dict[str, dict[str, str]] = json.loads(path.read_text())
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "ping", help="check that every sample upload still serves the samples"
    )
    upload_parser = commands.add_parser("upload", help="publish the samples again")
    upload_parser.add_argument("host", choices=("pixeldrain", "gofile", "cyberdrop"))
    args = parser.parse_args(argv)

    manifest = load_manifest(MANIFEST)
    if args.command == "upload":
        links = upload(args.host, SAMPLE_DIR)
        manifest[args.host] = {
            k: links[k] for k in (*ALBUMS, SINGLE_FILE) if k in links
        }
        MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
        print(json.dumps(manifest[args.host], indent=2))
        return 0

    results = ping(manifest, SAMPLE_DIR)
    print(report(results))
    return 1 if any(r.problem for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
