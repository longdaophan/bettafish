"""Optional, local plugin bridge for public social-source discovery."""

from .app import create_app
from .registry import PluginRegistry, discover_plugins
from .service import SocialSourceService

__all__ = ["PluginRegistry", "SocialSourceService", "create_app", "discover_plugins"]
