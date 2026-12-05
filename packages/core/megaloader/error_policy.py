from typing import NoReturn

from megaloader.exceptions import ExtractionError


def classify_failure(
    http_status: int | None = None, *, category: str | None = None
) -> str:
    """
    Return the error category: the plugin's own when it gives one, else the
    one the HTTP status implies. A plugin maps its platform's API statuses to a
    category itself, because their meaning is platform-specific.
    """
    if category:
        return category
    if http_status == 429:
        return "rate_limit"
    if http_status == 401:
        return "auth"
    if http_status in {403, 404}:
        return "access"
    if http_status is not None:
        return "request"
    return "unknown"


def build_extraction_error(
    detail: str,
    *,
    source: str | None = None,
    url: str | None = None,
    http_status: int | None = None,
    provider_status: str | None = None,
    category: str | None = None,
    cause: Exception | None = None,
) -> ExtractionError:
    return ExtractionError(
        detail,
        source=source,
        url=url,
        http_status=http_status,
        provider_status=provider_status,
        category=classify_failure(http_status, category=category),
        cause=cause,
    )


def raise_extraction_error(
    detail: str,
    *,
    source: str | None = None,
    url: str | None = None,
    http_status: int | None = None,
    provider_status: str | None = None,
    category: str | None = None,
    cause: Exception | None = None,
) -> NoReturn:
    raise build_extraction_error(
        detail,
        source=source,
        url=url,
        http_status=http_status,
        provider_status=provider_status,
        category=category,
        cause=cause,
    )
