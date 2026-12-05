from collections.abc import Callable
from types import ModuleType

import pytest

from fastapi.testclient import TestClient

from tests.servers import UpstashStub


VALIDATE = {"url": "https://pixeldrain.com/u/abc"}


def limited_app(
    load_app: Callable[..., ModuleType], upstash: UpstashStub, **env: str
) -> ModuleType:
    return load_app(
        UPSTASH_REDIS_REST_URL=upstash.base_url,
        UPSTASH_REDIS_REST_TOKEN="token",
        API_RATE_LIMIT_REQUESTS="2",
        **env,
    )


def forwarded(client: TestClient, address: str):
    return client.post("/validate", json=VALIDATE, headers={"X-Forwarded-For": address})


def test_forwarded_callers_get_separate_buckets_on_vercel(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash, VERCEL="1"), host="76.76.21.1")

    statuses = [forwarded(client, "198.51.100.1").status_code for _ in range(3)]
    other_caller = forwarded(client, "198.51.100.2")

    assert statuses == [200, 200, 429]
    assert other_caller.status_code == 200
    assert "ratelimit:198.51.100.1" in upstash.keys


def test_left_most_forwarded_address_is_the_caller(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash, VERCEL="1"))

    forwarded(client, "198.51.100.1, 10.0.0.1, 76.76.21.1")

    assert upstash.keys[0] == "ratelimit:198.51.100.1"


def test_forwarded_header_is_ignored_without_trusted_proxy(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash), host="203.0.113.9")

    statuses = [forwarded(client, f"198.51.100.{n}").status_code for n in range(3)]

    assert statuses == [200, 200, 429]
    assert upstash.keys[0] == "ratelimit:203.0.113.9"


def test_trust_can_be_switched_off_on_vercel(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    app = limited_app(load_app, upstash, VERCEL="1", API_TRUST_PROXY="false")
    client = make_client(app, host="203.0.113.9")

    forwarded(client, "198.51.100.1")

    assert upstash.keys[0] == "ratelimit:203.0.113.9"


def test_trust_can_be_switched_on_outside_vercel(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash, API_TRUST_PROXY="true"))

    forwarded(client, "198.51.100.1")

    assert upstash.keys[0] == "ratelimit:198.51.100.1"


@pytest.mark.parametrize(
    "value",
    ["not-an-ip", "198.51.100.1/../../flushall", "198.51.100.1?x=1", "", "999.1.1.1"],
)
def test_invalid_forwarded_address_falls_back_to_socket_address(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
    value: str,
) -> None:
    client = make_client(limited_app(load_app, upstash, VERCEL="1"), host="203.0.113.9")

    forwarded(client, value)

    assert upstash.keys[0] == "ratelimit:203.0.113.9"


def test_ipv6_forwarded_address_is_a_valid_caller(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash, VERCEL="1"))

    forwarded(client, "2001:db8::1")

    assert upstash.keys[0] == "ratelimit:2001:db8::1"


def test_socket_address_reaches_redis_as_a_json_value(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash), host="a/b?c#d e")

    client.post("/validate", json=VALIDATE)

    assert upstash.keys[0] == "ratelimit:a/b?c#d e"


def test_limited_caller_is_told_when_the_window_ends(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    app = limited_app(load_app, upstash, API_RATE_LIMIT_WINDOW="45")
    client = make_client(app)

    responses = [client.post("/validate", json=VALIDATE) for _ in range(3)]

    assert [r.status_code for r in responses] == [200, 200, 429]
    assert responses[2].headers["Retry-After"] == "45"
    assert upstash.ttls == {"ratelimit:203.0.113.9": 45}


def test_counter_window_is_not_restarted_by_later_requests(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    client = make_client(limited_app(load_app, upstash))
    client.post("/validate", json=VALIDATE)
    upstash.ttls["ratelimit:203.0.113.9"] = 7

    responses = [client.post("/validate", json=VALIDATE) for _ in range(2)]

    assert responses[1].headers["Retry-After"] == "7"


def test_request_is_allowed_when_redis_fails(
    load_app: Callable[..., ModuleType],
    make_client: Callable[..., TestClient],
    upstash: UpstashStub,
) -> None:
    upstash.fail = True
    client = make_client(limited_app(load_app, upstash))

    statuses = [client.post("/validate", json=VALIDATE).status_code for _ in range(3)]

    assert statuses == [200, 200, 200]
