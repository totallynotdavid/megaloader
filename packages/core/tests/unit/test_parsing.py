import pytest

from megaloader.exceptions import ExtractionError
from megaloader.plugins.rule34 import parse_api_posts


_API = "https://api.rule34.xxx/index.php"


@pytest.mark.unit
def test_parse_api_posts_returns_post_elements() -> None:
    xml = (
        b'<posts count="2">'
        b'<post id="10" file_url="https://img.rule34.xxx/a.jpg"/>'
        b'<post id="11" file_url="https://img.rule34.xxx/b.png"/>'
        b"</posts>"
    )

    posts = parse_api_posts(xml, _API)

    assert [p.get("id") for p in posts] == ["10", "11"]
    assert [p.get("file_url") for p in posts] == [
        "https://img.rule34.xxx/a.jpg",
        "https://img.rule34.xxx/b.png",
    ]


@pytest.mark.unit
def test_parse_api_posts_raises_protocol_for_non_xml() -> None:
    # The API answers rate limits and outages with plain text, not XML.
    with pytest.raises(ExtractionError) as excinfo:
        parse_api_posts(b"503 Service Temporarily Unavailable", _API)

    assert excinfo.value.category == "protocol"


@pytest.mark.unit
def test_parse_api_posts_raises_auth_for_an_error_element() -> None:
    xml = b'<?xml version="1.0"?><error>Missing authentication.</error>'

    with pytest.raises(ExtractionError) as excinfo:
        parse_api_posts(xml, _API)

    assert excinfo.value.category == "auth"
    assert "Missing authentication" in excinfo.value.detail
