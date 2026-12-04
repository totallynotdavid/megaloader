from megaloader.plugin import BasePlugin
from megaloader.plugins.bunkr import Bunkr
from megaloader.plugins.cyberdrop import Cyberdrop
from megaloader.plugins.fapello import Fapello
from megaloader.plugins.gofile import Gofile
from megaloader.plugins.pixeldrain import PixelDrain
from megaloader.plugins.pixiv import Pixiv
from megaloader.plugins.rule34 import Rule34
from megaloader.plugins.thothub_to import ThothubTO
from megaloader.plugins.thothub_vip import ThothubVIP
from megaloader.plugins.thotslife import Thotslife


PLUGINS: tuple[type[BasePlugin], ...] = (
    Bunkr,
    Cyberdrop,
    Fapello,
    Gofile,
    PixelDrain,
    Pixiv,
    Rule34,
    ThothubTO,
    ThothubVIP,
    Thotslife,
)

PLUGIN_REGISTRY: dict[str, type[BasePlugin]] = {
    domain: plugin for plugin in PLUGINS for domain in plugin.domains
}

PLUGIN_NAME_REGISTRY: dict[str, type[BasePlugin]] = {
    plugin.name: plugin for plugin in PLUGINS
}


def get_plugin_for_domain(domain: str) -> type[BasePlugin] | None:
    """Resolve a host to its plugin; a registered domain also covers its subdomains."""
    labels = domain.lower().strip().rstrip(".").split(".")
    for start in range(len(labels) - 1):
        plugin = PLUGIN_REGISTRY.get(".".join(labels[start:]))
        if plugin is not None:
            return plugin
    return None


def get_plugin_by_name(name: str) -> type[BasePlugin] | None:
    return PLUGIN_NAME_REGISTRY.get(name.lower().strip())
