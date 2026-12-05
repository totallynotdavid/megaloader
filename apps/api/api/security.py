import ipaddress
import logging
import socket

from urllib.parse import ParseResult, urlparse

import httpx2

from fastapi import HTTPException, Request
from megaloader.plugins import get_plugin_for_domain

from api.config import (
    ALLOWED_PLUGINS,
    RATE_LIMIT_REQUESTS,
    RATE_LIMIT_WINDOW,
    TRUST_PROXY_HEADERS,
    UNKNOWN_CLIENT,
    UPSTASH_REDIS_TOKEN,
    UPSTASH_REDIS_URL,
)


logger = logging.getLogger(__name__)


class NonPublicURLError(ValueError):
    """A URL that must not be fetched because it does not lead to a public host."""


def parse_url(url: str) -> ParseResult:
    """Parse a URL and force validation of its port."""
    parsed = urlparse(url)
    _ = parsed.port
    return parsed


def client_ip_from(request: Request) -> str:
    """
    Identify the caller for rate limiting.

    Behind a trusted proxy this is the left-most X-Forwarded-For entry, provided
    it parses as an IP address. Otherwise it is the socket address.
    """
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        candidate = forwarded.split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            logger.debug("Ignoring invalid X-Forwarded-For entry")

    return request.client.host if request.client is not None else UNKNOWN_CLIENT


def ensure_public_url(url: str) -> None:
    """
    Raise NonPublicURLError unless url is HTTP(S) and its host resolves only to
    global addresses.

    Download URLs come from upstream page content, so a hostile host can aim
    them at loopback, private or link-local addresses (cloud metadata, internal
    services). The check must run on every redirect hop, not just the first URL.

    The resolved address is not pinned for the connection, so a host that
    answers this lookup with a public address and the connection with a private
    one gets through. The guard does not cover DNS rebinding.
    """
    try:
        parsed = parse_url(url)
    except ValueError as e:
        msg = "Malformed download URL"
        raise NonPublicURLError(msg) from e

    host = parsed.hostname
    if parsed.scheme not in ("http", "https"):
        msg = f"Refusing non-HTTP(S) download URL: {parsed.scheme or 'no scheme'}"
        raise NonPublicURLError(msg)

    if not host:
        msg = "Download URL has no host"
        raise NonPublicURLError(msg)

    try:
        infos = socket.getaddrinfo(host, parsed.port or 0, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as e:
        # UnicodeError: IDNA encoding rejects empty and over-long labels.
        msg = f"Could not resolve download host: {host}"
        raise NonPublicURLError(msg) from e

    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        # An IPv4-mapped IPv6 address reaches the IPv4 host behind it.
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        if not address.is_global or address.is_multicast:
            msg = f"Refusing download from non-public address: {host}"
            raise NonPublicURLError(msg)


def allowed_source(url: str) -> tuple[str, str]:
    """
    Return the host and plugin name of a URL whose platform the API serves.

    Raises HTTPException(400) for a malformed URL and HTTPException(403) for a
    host that no allowed plugin covers.
    """
    try:
        parsed = parse_url(url)
    except ValueError as e:
        raise HTTPException(400, "Invalid URL format") from e

    host = parsed.hostname
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(400, "Only HTTP(S) URLs allowed")

    if not host:
        raise HTTPException(400, "Invalid URL format")

    # Reject credentials because they obscure the destination host.
    if "@" in parsed.netloc:
        raise HTTPException(400, "Credentials in URL not allowed")

    plugin = get_plugin_for_domain(host)
    if plugin is None or plugin.name not in ALLOWED_PLUGINS:
        logger.warning("Domain not allowed", extra={"domain": host, "status_code": 403})
        supported = ", ".join(sorted(ALLOWED_PLUGINS))
        raise HTTPException(403, f"Domain '{host}' not allowed. Supported: {supported}")

    return host, plugin.name


def check_rate_limit(client_ip: str) -> None:
    """
    Count the request against the caller's window in Upstash Redis.

    Raises HTTPException(429) past the limit. Allows the request when Redis is
    not configured or does not answer.
    """
    if not UPSTASH_REDIS_URL or not UPSTASH_REDIS_TOKEN:
        logger.debug("Rate limiting disabled (no Redis configured)")
        return

    key = f"ratelimit:{client_ip}"
    # One transaction starts the window and counts the request, so a counter
    # can never exist without an expiry and lock its caller out for good.
    commands = [
        ["SET", key, "0", "EX", str(RATE_LIMIT_WINDOW), "NX"],
        ["INCR", key],
        ["TTL", key],
    ]
    try:
        response = httpx2.post(
            f"{UPSTASH_REDIS_URL}/multi-exec",
            headers={"Authorization": f"Bearer {UPSTASH_REDIS_TOKEN}"},
            json=commands,
            timeout=2.0,
        )
        response.raise_for_status()
        _, count, ttl = (reply["result"] for reply in response.json())
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        logger.exception("Rate limit check failed, allowing request")
        return

    if count > RATE_LIMIT_REQUESTS:
        retry_after = max(1, ttl)
        logger.warning(
            "Rate limit exceeded",
            extra={"client_ip": client_ip, "count": count, "status_code": 429},
        )
        raise HTTPException(
            429,
            f"Rate limit exceeded. Retry in {retry_after}s",
            headers={"Retry-After": str(retry_after)},
        )
