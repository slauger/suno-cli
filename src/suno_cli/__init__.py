"""
suno-cli: CLI tool for generating songs with Suno AI
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sunoapi-cli")
except PackageNotFoundError:  # Running from a source tree that is not installed
    __version__ = "0.0.0"

__author__ = "Simon Lauger"

from .api import SunoClient

__all__ = ["SunoClient"]
