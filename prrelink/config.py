from __future__ import annotations

import copy
import json
from pathlib import Path

from .defaults import DEFAULT_CONFIG


APP_DIR = Path.home() / "Library" / "Application Support" / "PRRelink"
CONFIG_PATH = APP_DIR / "config.json"


def default_config() -> dict:
    return copy.deepcopy(DEFAULT_CONFIG)


def _normalize_mapping(item: dict) -> dict:
    return {
        "name": str(item.get("name", "")).strip(),
        "mac_root": str(item.get("mac_root", "")).strip(),
        "windows_unc_root": str(item.get("windows_unc_root", "")).strip(),
        "windows_drive_root": str(item.get("windows_drive_root", "")).strip(),
    }


def _merge_defaults(loaded: dict) -> dict:
    merged = default_config()
    if not isinstance(loaded, dict):
        return merged

    preferred = loaded.get("preferred_windows_style")
    if preferred in {"unc", "drive"}:
        merged["preferred_windows_style"] = preferred

    mappings = loaded.get("root_mappings")
    if isinstance(mappings, list):
        default_mappings = [_normalize_mapping(item) for item in merged.get("root_mappings", [])]
        merged_by_name = {
            item["name"]: copy.deepcopy(item)
            for item in default_mappings
            if item.get("name")
        }
        custom_mappings = []
        for item in mappings:
            if not isinstance(item, dict):
                continue
            normalized = _normalize_mapping(item)
            name = normalized.get("name")
            if name and name in merged_by_name:
                merged_item = copy.deepcopy(merged_by_name[name])
                for field in ("mac_root", "windows_unc_root", "windows_drive_root"):
                    if normalized[field]:
                        merged_item[field] = normalized[field]
                merged_by_name[name] = merged_item
                continue
            if any(normalized.values()):
                custom_mappings.append(normalized)

        merged["root_mappings"] = []
        for item in default_mappings:
            name = item.get("name")
            if name and name in merged_by_name:
                merged["root_mappings"].append(merged_by_name[name])
        merged["root_mappings"].extend(custom_mappings)
    return merged


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return default_config()

    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_config()
    return _merge_defaults(data)


def save_config(config: dict) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(_merge_defaults(config), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
