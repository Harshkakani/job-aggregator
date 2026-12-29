"""Importing the package registers every adapter."""
from . import boards, generic, gmail_alerts, html_boards, json_boards, oracle, workday  # noqa: F401
from .base import REGISTRY, Adapter, Context  # noqa: F401
