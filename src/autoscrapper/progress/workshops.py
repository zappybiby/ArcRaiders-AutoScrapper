from __future__ import annotations

import re
from typing import Dict, List


def _norm_key(key: str) -> str:
    normalized = str(key).strip().lower().replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", normalized)


HIDEOUT_ALIASES = {
    "gunsmith": "weapon_bench",
    "weapon bench": "weapon_bench",
    "weapon_bench": "weapon_bench",
    "gear bench": "equipment_bench",
    "gear_bench": "equipment_bench",
    "equipment bench": "equipment_bench",
    "equipment_bench": "equipment_bench",
    "medical lab": "med_station",
    "medical_lab": "med_station",
    "med station": "med_station",
    "med_station": "med_station",
    "explosives station": "explosives_bench",
    "explosives_station": "explosives_bench",
    "explosives bench": "explosives_bench",
    "explosives_bench": "explosives_bench",
    "utility station": "utility_bench",
    "utility_station": "utility_bench",
    "utility bench": "utility_bench",
    "utility_bench": "utility_bench",
    "scrappy": "scrappy",
    "refiner": "refiner",
    "stash": "stash",
    "workbench": "workbench",
}


def normalize_hideout_levels(
    input_levels: Dict[str, int] | None, hideout_modules: List[dict]
) -> Dict[str, int]:
    out: Dict[str, int] = {}
    if not input_levels:
        return out

    name_to_id = {
        _norm_key(mod.get("name", "")): mod.get("id") for mod in hideout_modules
    }

    for raw_key, raw_level in input_levels.items():
        key = _norm_key(raw_key)
        alias_id = HIDEOUT_ALIASES.get(key)
        by_name_id = name_to_id.get(key)
        module_id = alias_id or by_name_id or raw_key

        try:
            level_num = int(raw_level)
        except TypeError, ValueError:
            raise ValueError(
                f"Invalid hideout level for '{raw_key}': {raw_level}"
            ) from None
        if level_num < 0:
            raise ValueError(f"Invalid hideout level for '{raw_key}': {raw_level}")

        out[module_id] = level_num

    return out
