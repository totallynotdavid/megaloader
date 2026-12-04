import json

from pathlib import Path


# Links to the repository's own sample media; scripts/fixtures.py keeps them
# alive and rewrites them after a re-upload.
_UPLOADS = json.loads(
    (Path(__file__).parent.parent / "sample" / "uploads.json").read_text()
)

BUNKR_URLS: dict[str, str] = _UPLOADS["bunkr"]
CYBERDROP_URLS: dict[str, str] = _UPLOADS["cyberdrop"]
GOFILE_URLS: dict[str, str] = _UPLOADS["gofile"]
PIXELDRAIN_URLS: dict[str, str] = _UPLOADS["pixeldrain"]

FAPELLO_URLS = {
    "model": "https://fapello.com/narabask/",
}

PIXIV_URLS = {
    "artwork": "https://www.pixiv.net/en/artworks/51400046",
}

RULE34_URLS = {
    "tags": "https://rule34.xxx/index.php?page=post&s=list&tags=blame!+vest",
    "single_post": "https://rule34.xxx/index.php?page=post&s=view&id=15121890",
}

THOTHUB_TO_URLS = {
    "album": "https://thothub.to/albums/42718/yurasweb/",
    "single_video": "https://thothub.to/videos/726266/roses-are-rosie/",
}

THOTHUB_VIP_URLS = {
    "album": "https://thothub.vip/album/14055/the-sexy-asian-office-manager/",
    "single_video": "https://thothub.vip/video/101851/sky-bri-couch-sextape-naked-and-humping-interview-video-fc516a2/",
}

THOTSLIFE_URLS = {
    "post": "https://thotslife.com/belle-delphine-chihiro-cosplay-outdoor-onlyfans-set-leaked/",
}
