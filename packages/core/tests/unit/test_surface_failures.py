"""Provider responses with invalid shapes must raise extraction errors."""

import json

from collections.abc import Mapping

import pytest
import requests

from megaloader.error_policy import build_extraction_error
from megaloader.exceptions import ExtractionError
from megaloader.fetcher import Request, RequestsFetcher, Response
from megaloader.plugin import BasePlugin
from megaloader.plugins.bunkr import Bunkr
from megaloader.plugins.cyberdrop import Cyberdrop
from megaloader.plugins.gofile import Gofile, website_token
from megaloader.plugins.pixeldrain import PixelDrain
from megaloader.plugins.pixiv import Pixiv
from megaloader.plugins.rule34 import Rule34
from megaloader.plugins.thothub_to import ThothubTO
from megaloader.plugins.thothub_vip import ThothubVIP

from tests.helpers import fake_fetcher


def _run(plugin: BasePlugin, routes: dict[str, str]) -> None:
    list(plugin.extract(fake_fetcher(routes)))


class _CannedAdapter(requests.adapters.BaseAdapter):
    def send(self, request, **kwargs):  # type: ignore[no-untyped-def]
        raw = requests.Response()
        raw.status_code = 200
        raw.url = request.url
        raw._content = b"<html>Just a moment...</html>"
        raw.encoding = "utf-8"
        return raw

    def close(self) -> None:
        pass


@pytest.mark.unit
def test_non_json_body_raises_protocol_error() -> None:
    session = requests.Session()
    session.mount("https://", _CannedAdapter())
    fetch = RequestsFetcher("bunkr", session=session)

    response = fetch(Request("https://api.example.com/v1"))
    with pytest.raises(ExtractionError) as excinfo:
        response.json()

    error = excinfo.value
    assert error.category == "protocol"
    assert error.source == "bunkr"
    assert error.url == "https://api.example.com/v1"
    assert error.http_status == 200
    assert isinstance(error.cause, ValueError)


@pytest.mark.unit
def test_json_body_still_decodes() -> None:
    response = Response("https://x.test", 200, '{"a": 1}', b'{"a": 1}')

    assert response.json() == {"a": 1}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("plugin", "url"),
    [
        (Bunkr, "https://bunkr.si/v/something"),
        (Cyberdrop, "https://cyberdrop.cr/v/something"),
        (ThothubTO, "https://thothub.to/categories/something/"),
        (ThothubVIP, "https://thothub.vip/categories/something/"),
    ],
)
def test_unrecognized_url_shape_raises_value_error(
    plugin: type[BasePlugin], url: str
) -> None:
    with pytest.raises(ValueError, match="Unrecognized"):
        _run(plugin(url), {})


_RULE34_LISTING = "https://rule34.xxx/index.php?page=post&s=list&tags=foo"
_RULE34_API = "https://api.rule34.xxx/index.php"


def _rule34_api() -> Rule34:
    return Rule34(_RULE34_LISTING, api_key="k", user_id="1")


@pytest.mark.unit
def test_rule34_api_non_xml_body_raises() -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(_rule34_api(), {_RULE34_API: "maintenance in progress"})

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _RULE34_API


@pytest.mark.unit
def test_rule34_api_empty_page_ends_pagination() -> None:
    routes = {_RULE34_API: '<?xml version="1.0"?><posts count="0" offset="0"/>'}

    assert list(_rule34_api().extract(fake_fetcher(routes))) == []


@pytest.mark.unit
def test_rule34_without_credentials_raises_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RULE34_API_KEY", raising=False)
    monkeypatch.delenv("RULE34_USER_ID", raising=False)

    with pytest.raises(ExtractionError) as excinfo:
        _run(Rule34(_RULE34_LISTING), {})

    assert excinfo.value.category == "auth"
    assert "RULE34_API_KEY" in excinfo.value.detail


@pytest.mark.unit
def test_rule34_single_post_reads_one_api_page() -> None:
    requests_seen: list[Request] = []
    body = '<posts count="1"><post id="7" file_url="https://img.rule34.xxx/a.jpg"/></posts>'

    def fetch(request: Request) -> Response:
        requests_seen.append(request)
        return Response(request.url, 200, body, body.encode())

    plugin = Rule34(
        "https://rule34.xxx/index.php?page=post&s=view&id=7", api_key="k", user_id="1"
    )
    items = list(plugin.extract(fetch))

    assert [(i.source_id, i.collection_name) for i in items] == [("7", "post_7")]
    assert len(requests_seen) == 1
    assert requests_seen[0].params is not None
    assert requests_seen[0].params["id"] == "7"


_BUNKR_FILE = "https://bunkr.si/f/abc"
_BUNKR_MEDIA_API = "https://dl.bunkr.cr/api/_001_v2"
_BUNKR_PAGE = (
    '<meta property="og:title" content="Clip title">'
    '<a class="btn btn-main" href="https://dl.bunkr.cr/file/123">Download</a>'
)
_BUNKR_MEDIA = {
    "mediafiles": "https://c1.cdn.cr",
    "path": "/storage/media/u.mp4",
    "original": "clip one.mp4",
}
_BUNKR_SIGNATURE = {"token": "t0k", "ex": 1796383915}


def _bunkr_routes(media: object, signature: object) -> dict[str, str]:
    return {
        _BUNKR_FILE: _BUNKR_PAGE,
        _BUNKR_MEDIA_API: json.dumps(media),
        Bunkr.SIGN_URL: json.dumps(signature),
    }


@pytest.mark.unit
def test_bunkr_signs_the_storage_path() -> None:
    routes = _bunkr_routes(_BUNKR_MEDIA, _BUNKR_SIGNATURE)

    items = list(Bunkr(_BUNKR_FILE).extract(fake_fetcher(routes)))

    assert [(i.download_url, i.filename, i.headers) for i in items] == [
        (
            "https://c1.cdn.cr/storage/media/u.mp4"
            "?n=clip+one.mp4&token=t0k&ex=1796383915",
            "clip one.mp4",
            {},
        )
    ]


@pytest.mark.unit
def test_bunkr_without_original_name_uses_page_title() -> None:
    media = {k: v for k, v in _BUNKR_MEDIA.items() if k != "original"}

    items = list(
        Bunkr(_BUNKR_FILE).extract(fake_fetcher(_bunkr_routes(media, _BUNKR_SIGNATURE)))
    )

    assert [i.filename for i in items] == ["Clip title"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "media",
    [
        {"path": "/storage/media/u.mp4"},
        {"mediafiles": "https://c1.cdn.cr"},
        {"mediafiles": "", "path": "/storage/media/u.mp4"},
        {"mediafiles": "c1.cdn.cr", "path": "/storage/media/u.mp4"},
        ["not", "a", "mapping"],
    ],
)
def test_bunkr_incomplete_media_payload_raises(media: object) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Bunkr(_BUNKR_FILE), _bunkr_routes(media, _BUNKR_SIGNATURE))

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _BUNKR_MEDIA_API


@pytest.mark.unit
@pytest.mark.parametrize(
    "signature",
    [
        {"token": "t0k"},
        {"ex": 1796383915},
        {"token": "", "ex": 1},
        {"token": "t", "ex": "soon"},
    ],
)
def test_bunkr_incomplete_signature_raises(signature: object) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Bunkr(_BUNKR_FILE), _bunkr_routes(_BUNKR_MEDIA, signature))

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == Bunkr.SIGN_URL


_GOFILE_ACCOUNTS = "https://api.gofile.io/accounts"
_GOFILE_CONTENTS = "https://api.gofile.io/contents/abc123"


@pytest.fixture
def gofile_guest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOFILE_TOKEN", raising=False)
    monkeypatch.setattr("megaloader.plugins.gofile._token_cache", {})


@pytest.mark.unit
def test_gofile_guest_response_without_token_raises(gofile_guest: None) -> None:
    routes = {_GOFILE_ACCOUNTS: '{"status": "ok", "data": {}}'}

    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), routes)

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _GOFILE_ACCOUNTS


@pytest.mark.unit
@pytest.mark.parametrize(
    "body",
    [
        '["not", "a", "mapping"]',
        '{"status": "ok", "data": "oops"}',
        '{"status": "ok", "data": ["token"]}',
        '{"status": "ok", "data": null}',
    ],
)
def test_gofile_guest_response_with_wrong_shape_raises(
    gofile_guest: None, body: str
) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), {_GOFILE_ACCOUNTS: body})

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _GOFILE_ACCOUNTS


def _gofile_contents_body(body: object) -> dict[str, str]:
    return {
        _GOFILE_ACCOUNTS: '{"status": "ok", "data": {"token": "t"}}',
        _GOFILE_CONTENTS: json.dumps(body),
    }


def _gofile_contents(child: object) -> dict[str, str]:
    body = {"status": "ok", "data": {"name": "folder", "children": {"1": child}}}
    return _gofile_contents_body(body)


@pytest.mark.unit
@pytest.mark.parametrize(
    "body",
    [
        ["not", "a", "mapping"],
        {"status": "ok", "data": "oops"},
        {"status": "ok", "data": {"name": "folder", "children": ["a.mp4"]}},
        {"status": "ok"},
        {"status": "ok", "data": {"name": "folder"}},
    ],
)
def test_gofile_contents_with_wrong_shape_raises(
    gofile_guest: None, body: object
) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents_body(body))

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _GOFILE_CONTENTS


@pytest.mark.unit
@pytest.mark.parametrize(
    "child",
    [
        {"id": "1", "name": "a.mp4", "link": "https://x/a.mp4"},
        {"type": "", "id": "1"},
        {"type": None, "id": "1"},
    ],
)
def test_gofile_child_entry_without_type_raises(
    gofile_guest: None, child: object
) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents(child))

    assert excinfo.value.category == "protocol"
    assert "type" in excinfo.value.detail


@pytest.mark.unit
def test_gofile_items_carry_the_account_cookie(gofile_guest: None) -> None:
    child = {"type": "file", "id": "1", "name": "a.mp4", "link": "https://x/a.mp4"}

    plugin = Gofile("https://gofile.io/d/abc123")
    (item,) = plugin.extract(fake_fetcher(_gofile_contents(child)))

    assert item.headers == {"Cookie": "accountToken=t"}


@pytest.mark.unit
def test_gofile_rejected_website_token_names_the_salt(gofile_guest: None) -> None:
    rejected = build_extraction_error(
        "gofile request failed (401)", source="gofile", http_status=401
    )
    routes = {
        _GOFILE_ACCOUNTS: '{"status": "ok", "data": {"token": "t"}}',
        _GOFILE_CONTENTS: rejected,
    }

    with pytest.raises(ExtractionError) as excinfo:
        list(Gofile("https://gofile.io/d/abc123").extract(fake_fetcher(routes)))

    assert excinfo.value.category == "auth"
    assert "GOFILE_SALT" in excinfo.value.detail


@pytest.mark.unit
def test_gofile_empty_children_is_an_empty_folder(gofile_guest: None) -> None:
    body = {"status": "ok", "data": {"name": "folder", "children": {}}}

    plugin = Gofile("https://gofile.io/d/abc123")

    assert list(plugin.extract(fake_fetcher(_gofile_contents_body(body)))) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("status", "category"),
    [
        ("error-rateLimit", "rate_limit"),
        ("error-notPremium", "access"),
        ("error-notFound", "access"),
        ("error-passwordRequired", "access"),
        ("error-something-new", "unknown"),
    ],
)
def test_gofile_api_status_sets_the_category(
    gofile_guest: None, status: str, category: str
) -> None:
    body = {"status": status, "data": {"message": "nope"}}

    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents_body(body))

    assert excinfo.value.category == category
    assert excinfo.value.provider_status == status
    assert excinfo.value.detail == f"gofile API error: {status} (nope)"


@pytest.mark.unit
def test_gofile_failed_guest_account_reports_its_status(gofile_guest: None) -> None:
    routes = {_GOFILE_ACCOUNTS: '{"status": "error-rateLimit"}'}

    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), routes)

    assert excinfo.value.category == "rate_limit"
    assert excinfo.value.url == _GOFILE_ACCOUNTS


@pytest.mark.unit
def test_gofile_salt_is_read_when_signing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOFILE_SALT", raising=False)
    builtin = website_token("t")

    monkeypatch.setenv("GOFILE_SALT", "rotated")

    assert website_token("t") != builtin


@pytest.mark.unit
@pytest.mark.parametrize("child", ["a.mp4", None, ["a.mp4"], 7])
def test_gofile_child_entry_that_is_not_a_mapping_raises(
    gofile_guest: None, child: object
) -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents(child))

    assert excinfo.value.category == "protocol"
    assert excinfo.value.url == _GOFILE_CONTENTS


@pytest.mark.unit
@pytest.mark.parametrize("missing", ["link", "name", "id"])
def test_gofile_file_entry_missing_field_raises(
    gofile_guest: None, missing: str
) -> None:
    child = {"type": "file", "id": "1", "name": "a.mp4", "link": "https://x/a.mp4"}
    del child[missing]

    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents(child))

    assert excinfo.value.category == "protocol"
    assert missing in excinfo.value.detail


@pytest.mark.unit
def test_gofile_folder_entries_are_not_validated_as_files(gofile_guest: None) -> None:
    routes = _gofile_contents({"type": "folder", "id": "2"})

    assert (
        list(Gofile("https://gofile.io/d/abc123").extract(fake_fetcher(routes))) == []
    )


_PIXELDRAIN_LIST = "https://pixeldrain.com/l/abc123"
_PIXELDRAIN_LIST_API = "https://pixeldrain.com/api/list/abc123"
_PIXELDRAIN_FILE = "https://pixeldrain.com/u/xyz789"
_PIXELDRAIN_FILE_API = "https://pixeldrain.com/api/file/xyz789/info"


@pytest.mark.unit
def test_pixeldrain_list_that_is_not_json_raises() -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(PixelDrain(_PIXELDRAIN_LIST), {_PIXELDRAIN_LIST_API: "<html>"})

    assert excinfo.value.category == "protocol"
    assert isinstance(excinfo.value.cause, ValueError)


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"files": {}},
        {"files": "a.jpg"},
        {"files": None},
        {"files": ["a.jpg"]},
        {"files": [None]},
        {"files": [{"name": "a.jpg"}]},
        {"files": [{"id": "a"}]},
        [],
        "oops",
    ],
)
def test_pixeldrain_changed_list_response_raises(payload: object) -> None:
    routes = {_PIXELDRAIN_LIST_API: json.dumps(payload)}

    with pytest.raises(ExtractionError) as excinfo:
        _run(PixelDrain(_PIXELDRAIN_LIST), routes)

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
@pytest.mark.parametrize("payload", [{}, {"name": "a.jpg"}, {"id": "a"}, []])
def test_pixeldrain_changed_file_info_raises(payload: object) -> None:
    routes = {_PIXELDRAIN_FILE_API: json.dumps(payload)}

    with pytest.raises(ExtractionError) as excinfo:
        _run(PixelDrain(_PIXELDRAIN_FILE), routes)

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
def test_pixeldrain_empty_list_is_an_empty_album() -> None:
    routes = {_PIXELDRAIN_LIST_API: '{"title": "t", "files": []}'}

    assert list(PixelDrain(_PIXELDRAIN_LIST).extract(fake_fetcher(routes))) == []


@pytest.mark.unit
def test_pixeldrain_list_items_take_the_list_title() -> None:
    routes = {
        _PIXELDRAIN_LIST_API: json.dumps(
            {"title": "trip", "files": [{"id": "a", "name": "a.jpg", "size": 5}]}
        )
    }

    items = list(PixelDrain(_PIXELDRAIN_LIST).extract(fake_fetcher(routes)))

    assert [(i.collection_name, i.download_url, i.size_bytes) for i in items] == [
        ("trip", "https://pixeldrain.com/api/file/a", 5)
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "url", ["https://pixeldrain.com/", "https://pixeldrain.com/x/abc"]
)
def test_pixeldrain_url_without_list_or_file_raises_value_error(url: str) -> None:
    with pytest.raises(ValueError, match="expected /l/ or /u/"):
        PixelDrain(url)


@pytest.mark.unit
def test_thothub_vip_malformed_metadata_raises() -> None:
    url = "https://thothub.vip/video/1/clip/"
    page = '<script type="application/ld+json">{oops}</script>'

    with pytest.raises(ExtractionError) as excinfo:
        _run(ThothubVIP(url), {url: page})

    assert excinfo.value.category == "protocol"
    assert isinstance(excinfo.value.cause, ValueError)


_PIXIV = "https://www.pixiv.net/ajax"
_NO_IMAGE_ROUTES = {
    f"{_PIXIV}/illust/123/pages": '{"error": false, "body": []}',
    f"{_PIXIV}/illust/123": '{"error": false, "body": {}}',
}


@pytest.mark.unit
def test_pixiv_requested_artwork_without_image_raises() -> None:
    with pytest.raises(ExtractionError) as excinfo:
        _run(Pixiv("https://www.pixiv.net/artworks/123"), _NO_IMAGE_ROUTES)

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
def test_pixiv_user_gallery_skips_unavailable_artwork() -> None:
    routes = {
        f"{_PIXIV}/user/9": (
            '{"error": false, "body": {"name": "artist", '
            '"imageBig": "https://i.pximg.net/avatar.jpg"}}'
        ),
        f"{_PIXIV}/user/9/profile/all": (
            '{"error": false, "body": {"illusts": {"123": null}, "manga": {}}}'
        ),
        **_NO_IMAGE_ROUTES,
    }

    items = list(Pixiv("https://www.pixiv.net/users/9").extract(fake_fetcher(routes)))

    assert [item.filename for item in items] == ["avatar.jpg"]


@pytest.mark.unit
@pytest.mark.parametrize("empty", ["[]", "{}"])
def test_pixiv_user_with_an_empty_work_kind_is_read_like_any_other(
    empty: str,
) -> None:
    routes = {
        f"{_PIXIV}/user/9": '{"error": false, "body": {"name": "artist"}}',
        f"{_PIXIV}/user/9/profile/all": (
            f'{{"error": false, "body": {{"illusts": {{"123": null}}, "manga": {empty}}}}}'
        ),
        **_NO_IMAGE_ROUTES,
    }

    assert (
        list(Pixiv("https://www.pixiv.net/users/9").extract(fake_fetcher(routes))) == []
    )


@pytest.mark.unit
def test_pixiv_work_list_that_is_not_an_object_raises() -> None:
    routes = {
        f"{_PIXIV}/user/9": '{"error": false, "body": {"name": "artist"}}',
        f"{_PIXIV}/user/9/profile/all": (
            '{"error": false, "body": {"illusts": ["123"], "manga": {}}}'
        ),
    }

    with pytest.raises(ExtractionError) as excinfo:
        _run(Pixiv("https://www.pixiv.net/users/9"), routes)

    assert excinfo.value.category == "protocol"


_NOT_TEXT = [7, ["x"]]


@pytest.mark.unit
@pytest.mark.parametrize("field", ["type", "link", "name", "id"])
@pytest.mark.parametrize("value", _NOT_TEXT)
def test_gofile_file_entry_field_that_is_not_text_raises(
    gofile_guest: None, field: str, value: object
) -> None:
    child = {"type": "file", "id": "1", "name": "a.mp4", "link": "https://x/a.mp4"}
    child[field] = value  # type: ignore[assignment]

    with pytest.raises(ExtractionError) as excinfo:
        _run(Gofile("https://gofile.io/d/abc123"), _gofile_contents(child))

    assert excinfo.value.category == "protocol"
    assert field in excinfo.value.detail


@pytest.mark.unit
@pytest.mark.parametrize("field", ["id", "name"])
@pytest.mark.parametrize("value", _NOT_TEXT)
@pytest.mark.parametrize("shape", ["list", "file"])
def test_pixeldrain_file_field_that_is_not_text_raises(
    field: str, value: object, shape: str
) -> None:
    entry = {"id": "a", "name": "a.jpg", field: value}
    if shape == "list":
        url, routes = _PIXELDRAIN_LIST, {_PIXELDRAIN_LIST_API: {"files": [entry]}}
    else:
        url, routes = _PIXELDRAIN_FILE, {_PIXELDRAIN_FILE_API: entry}

    with pytest.raises(ExtractionError) as excinfo:
        _run(PixelDrain(url), {k: json.dumps(v) for k, v in routes.items()})

    assert excinfo.value.category == "protocol"


_CYBERDROP_FILE = "https://cyberdrop.cr/f/xyz123"
_CYBERDROP_INFO = "https://api.cyberdrop.cr/api/file/info/xyz123"
_CYBERDROP_AUTH = "https://api.cyberdrop.cr/auth/xyz123"


def _cyberdrop_routes(info: Mapping[str, object], auth: object) -> dict[str, str]:
    return {_CYBERDROP_INFO: json.dumps(info), _CYBERDROP_AUTH: json.dumps(auth)}


@pytest.mark.unit
@pytest.mark.parametrize("field", ["name", "auth_url"])
@pytest.mark.parametrize("value", _NOT_TEXT)
def test_cyberdrop_info_field_that_is_not_text_raises(
    field: str, value: object
) -> None:
    info = {"name": "a.mp4", "auth_url": _CYBERDROP_AUTH, field: value}

    with pytest.raises(ExtractionError) as excinfo:
        _run(
            Cyberdrop(_CYBERDROP_FILE),
            _cyberdrop_routes(info, {"url": "https://cdn.example.com/a.mp4"}),
        )

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
@pytest.mark.parametrize("value", ["", 7, ["x"]])
def test_cyberdrop_auth_url_that_is_not_text_raises(value: object) -> None:
    info = {"name": "a.mp4", "auth_url": _CYBERDROP_AUTH}

    with pytest.raises(ExtractionError) as excinfo:
        _run(Cyberdrop(_CYBERDROP_FILE), _cyberdrop_routes(info, {"url": value}))

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
@pytest.mark.parametrize("value", _NOT_TEXT)
def test_thothub_vip_content_url_that_is_not_text_raises(value: object) -> None:
    url = "https://thothub.vip/video/1/clip/"
    metadata = json.dumps({"contentUrl": value, "name": "clip"})
    page = f'<script type="application/ld+json">{metadata}</script>'

    with pytest.raises(ExtractionError) as excinfo:
        _run(ThothubVIP(url), {url: page})

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
@pytest.mark.parametrize("value", _NOT_TEXT)
def test_pixiv_original_url_that_is_not_text_raises(value: object) -> None:
    routes = {
        f"{_PIXIV}/illust/123/pages": json.dumps(
            {"error": False, "body": [{"urls": {"original": value}}]}
        ),
        f"{_PIXIV}/illust/123": '{"error": false, "body": {"userName": "a"}}',
    }

    with pytest.raises(ExtractionError) as excinfo:
        _run(Pixiv("https://www.pixiv.net/artworks/123"), routes)

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
@pytest.mark.parametrize(
    "profile",
    [
        {"name": "artist", "imageBig": 7},
        {"name": "artist", "imageBig": ["x"]},
        {"name": "artist", "background": {"url": 7}},
        {"name": "artist", "background": {"url": ["x"]}},
    ],
)
def test_pixiv_profile_image_that_is_not_text_raises(
    profile: dict[str, object],
) -> None:
    routes = {f"{_PIXIV}/user/9": json.dumps({"error": False, "body": profile})}

    with pytest.raises(ExtractionError) as excinfo:
        _run(Pixiv("https://www.pixiv.net/users/9"), routes)

    assert excinfo.value.category == "protocol"


_SKIP_WARNING = "Skipping artwork"


@pytest.mark.unit
def test_pixiv_requested_artwork_raises_without_skip_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING"), pytest.raises(ExtractionError):
        _run(Pixiv("https://www.pixiv.net/artworks/123"), _NO_IMAGE_ROUTES)

    assert _SKIP_WARNING not in caplog.text


@pytest.mark.unit
def test_pixiv_gallery_warns_when_skipping_artwork(
    caplog: pytest.LogCaptureFixture,
) -> None:
    routes = {
        f"{_PIXIV}/user/9": '{"error": false, "body": {"name": "artist"}}',
        f"{_PIXIV}/user/9/profile/all": (
            '{"error": false, "body": {"illusts": {"123": null}, "manga": {}}}'
        ),
        **_NO_IMAGE_ROUTES,
    }

    with caplog.at_level("WARNING"):
        _run(Pixiv("https://www.pixiv.net/users/9"), routes)

    assert f"{_SKIP_WARNING} 123" in caplog.text
