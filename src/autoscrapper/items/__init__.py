"""Locations of the bundled and player-owned rules files."""

from pathlib import Path

DEFAULT_RULES_PATH = Path(__file__).with_name("items_rules.default.json")
CUSTOM_RULES_PATH = Path(__file__).with_name("items_rules.custom.json")
