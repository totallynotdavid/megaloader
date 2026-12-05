from abc import ABC, abstractmethod
from collections.abc import Generator
from typing import Any, ClassVar

from megaloader.fetcher import Fetcher, SessionConfig
from megaloader.item import DownloadItem


class BasePlugin(ABC):
    """Base class for site-specific extractors.

    A plugin performs no network I/O of its own. The engine resolves the URL to
    a plugin, builds a Fetcher, and passes it to extract(). Plugins describe
    each request as a Request and read back a Response, so parsing and traversal
    stay testable offline by substituting a fake Fetcher.

    A credential passed as a keyword option (e.g. password="secret") takes
    precedence over the plugin's environment variable, which is named for the
    platform, such as GOFILE_TOKEN or PIXIV_PHPSESSID.

    Subclasses override session_config() to declare site headers and auth
    cookies the fetcher should apply.

    A registered plugin declares `name`, the value of `extract(plugin=...)` and
    of error `source`, and `domains`, which also match their subdomains. A
    plugin class passed straight to `extract` needs neither; its name defaults
    to the lowercase class name.
    """

    name: ClassVar[str]
    domains: ClassVar[tuple[str, ...]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "name" not in cls.__dict__:
            cls.name = cls.__name__.lower()

    def __init__(self, url: str, **options: Any) -> None:
        if not url.strip():
            msg = "URL must be a non-empty string"
            raise ValueError(msg)

        self.url = url.strip()
        self.options = options

    @property
    def source(self) -> str:
        """Plugin name used to tag extraction errors."""
        return self.name

    def session_config(self) -> SessionConfig:
        """Override to declare site headers and auth cookies for the fetcher."""
        return SessionConfig()

    @abstractmethod
    def extract(self, fetch: Fetcher) -> Generator[DownloadItem, None, None]:
        """Yield downloadable items, fetching pages lazily through fetch.

        Yields items as they're discovered. Handles pagination, nested
        galleries, and so on by issuing further requests through fetch.

        Raises:
            ExtractionError: On network/HTTP/parsing failures.
        """
