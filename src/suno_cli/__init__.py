"""
suno-cli: CLI tool for generating songs with Suno AI
"""

__version__ = "0.2.0"
__author__ = "Simon Lauger"

from .api import SunoClient

__all__ = ["SunoClient"]
