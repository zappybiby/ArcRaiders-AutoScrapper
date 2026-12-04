"""Locations of the bundled and player-owned rules files."""

from pathlib import Path

from ..config import profile_dir

DEFAULT_RULES_PATH = Path(__file__).with_name("items_rules.default.json")
CUSTOM_RULES_PATH = profile_dir() / "items_rules.custom.json"
