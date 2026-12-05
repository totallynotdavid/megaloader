import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from megaloader.exceptions import ExtractionError, UnsupportedDomainError

from api import __version__
from api.config import (
    CORS_ALLOW_CREDENTIALS,
    CORS_ORIGINS,
    IS_PRODUCTION,
    MAX_FILE_COUNT,
    MAX_SIZE_BYTES,
    MAX_SIZE_MB,
    configure_logging,
)
from api.downloads import (
    SizeLimitExceededError,
    cleanup_temp,
    create_temp_dir,
    download_items,
)
from api.extraction import (
    extract_items,
    get_items_with_sizes,
    http_status_for_extraction_error,
)
from api.models import (
    DownloadPreview,
    DownloadRequest,
    URLValidation,
    ValidationResult,
)
from api.responses import create_file_response, create_zip
from api.security import allowed_source, check_rate_limit, client_ip_from
from api.utils import format_size


configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Megaloader API",
    description="Secure content extraction from whitelisted file hosting platforms",
    version=__version__,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=CORS_ALLOW_CREDENTIALS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(Exception)
def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled exception",
        extra={
            "client_ip": client_ip_from(request),
            "url": str(request.url),
            "method": request.method,
        },
    )

    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/")
async def root() -> dict[str, object]:
    return {
        "status": "online",
        "service": "Megaloader API",
        "version": app.version,
        "limits": {"max_size_mb": MAX_SIZE_MB, "max_files": MAX_FILE_COUNT},
        "endpoints": {"validate": "POST /validate", "download": "POST /download"},
        "docs": "/docs",
    }


# The endpoints are plain functions: extraction, size checks and downloads
# block, and FastAPI runs a plain endpoint in its threadpool instead of on the
# event loop.
@app.post("/validate")
def validate_endpoint(request: URLValidation, req: Request) -> ValidationResult:
    """Report the host and plugin of a URL whose platform the API serves."""
    client_ip = client_ip_from(req)

    url = request.url.strip()
    if not url:
        raise HTTPException(422, "URL required")

    domain, plugin = allowed_source(url)
    check_rate_limit(client_ip)

    logger.info(
        "URL validated",
        extra={"client_ip": client_ip, "domain": domain, "status_code": 200},
    )

    return ValidationResult(supported=True, domain=domain, plugin=plugin)


@app.post("/download", response_model=None)
def download_endpoint(
    request: DownloadRequest, req: Request
) -> DownloadPreview | Response:
    """
    Extract and download content from whitelisted URL.

    Security checks:
    1. URL presence
    2. Domain whitelist
    3. Rate limiting
    4. File count limits during extraction
    5. Size limits before download

    Returns preview if size >4MB, otherwise downloads files.
    """
    client_ip = client_ip_from(req)

    url = request.url.strip()
    if not url:
        raise HTTPException(422, "URL required")

    domain, _ = allowed_source(url)
    check_rate_limit(client_ip)

    logger.info("Download request", extra={"client_ip": client_ip, "domain": domain})

    try:
        items = extract_items(url, domain)
    except UnsupportedDomainError as e:
        raise HTTPException(400, f"Domain '{e.domain}' not supported") from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except ExtractionError as e:
        status, message = http_status_for_extraction_error(e)
        logger.exception(
            "Extraction failed",
            exc_info=not IS_PRODUCTION,
            extra={"client_ip": client_ip, "domain": domain, "status_code": status},
        )
        raise HTTPException(status, message) from e

    total_size, file_infos = get_items_with_sizes(items)

    if total_size > MAX_SIZE_BYTES:
        logger.info(
            "Size limit exceeded, returning preview",
            extra={
                "client_ip": client_ip,
                "domain": domain,
                "bytes": total_size,
                "status_code": 200,
            },
        )

        return DownloadPreview(
            total_size_bytes=total_size,
            total_size_mb=round(total_size / (1024 * 1024), 2),
            file_count=len(items),
            files=file_infos,
            exceeds_limit=True,
            limit_mb=MAX_SIZE_MB,
            message=f"Size {format_size(total_size)} exceeds {MAX_SIZE_MB}MB limit",
        )

    temp_dir = create_temp_dir()
    try:
        downloaded = download_items(items, temp_dir)

        logger.info(
            "Files downloaded",
            extra={"client_ip": client_ip, "domain": domain, "count": len(downloaded)},
        )

        if len(downloaded) == 1:
            return create_file_response(downloaded[0])

        return create_zip(downloaded, f"{domain}_download.zip")

    except SizeLimitExceededError as e:
        logger.warning(
            "Size limit exceeded while downloading",
            extra={"client_ip": client_ip, "domain": domain, "status_code": 413},
        )
        raise HTTPException(413, f"Content exceeds the {MAX_SIZE_MB}MB limit") from e

    except (RuntimeError, OSError, ValueError) as e:
        logger.exception("Download failed")
        raise HTTPException(500, "Download failed") from e

    finally:
        cleanup_temp(temp_dir)
