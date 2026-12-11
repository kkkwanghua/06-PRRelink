from __future__ import annotations

import copy
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from .defaults import DEFAULT_CONFIG


def _resolve_app_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PRRelink"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "PRRelink"
    return Path.home() / ".config" / "PRRelink"


APP_DIR = _resolve_app_dir()
CONFIG_PATH = APP_DIR / "config.json"
CONFIG_SCHEMA_VERSION = 2


def default_config() -> dict:
    return copy.deepcopy(DEFAULT_CONFIG)


def _clean_drive_root(value: str) -> str:
    text = value.strip()
    # 修正历史配置遗留的双反斜杠盘符（如 "T:\\\\" -> "T:\\"）
    if re.fullmatch(r"[A-Za-z]:\\{2,}", text):
        return text[:2] + "\\"
    return text


def _normalize_mapping(item: dict) -> dict:
    return {
        "name": str(item.get("name", "")).strip(),
        "mac_root": str(item.get("mac_root", "")).strip(),
        "windows_unc_root": str(item.get("windows_unc_root", "")).strip(),
        "windows_drive_root": _clean_drive_root(str(item.get("windows_drive_root", ""))),
    }


def normalize_config(config: dict) -> dict:
    """规范化用户明确保存的配置，尊重删除默认映射和清空字段操作。"""
    if not isinstance(config, dict):
        return default_config()

    preferred = config.get("preferred_windows_style", DEFAULT_CONFIG["preferred_windows_style"])
    if preferred not in {"unc", "drive"}:
        preferred = DEFAULT_CONFIG["preferred_windows_style"]

    raw_mappings = config.get("root_mappings")
    if isinstance(raw_mappings, list):
        mappings = [
            _normalize_mapping(item)
            for item in raw_mappings
            if isinstance(item, dict) and any(_normalize_mapping(item).values())
        ]
    else:
        mappings = [_normalize_mapping(item) for item in DEFAULT_CONFIG["root_mappings"]]

    return {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "preferred_windows_style": preferred,
        "root_mappings": mappings,
    }


def _merge_defaults(loaded: dict) -> dict:
    """兼容旧版（无 schema_version）配置的迁移合并。"""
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
    merged["schema_version"] = CONFIG_SCHEMA_VERSION
    return merged


def load_config(config_path: Path | None = None) -> dict:
    target_path = config_path or CONFIG_PATH
    if not target_path.exists():
        return default_config()

    try:
        data = json.loads(target_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default_config()

    if isinstance(data, dict) and int(data.get("schema_version", 0) or 0) >= CONFIG_SCHEMA_VERSION:
        return normalize_config(data)
    return _merge_defaults(data)


def save_config(config: dict, config_path: Path | None = None) -> dict:
    """原子保存用户配置，不再强行回填已删除的默认映射或已清空字段。"""
    target_path = config_path or CONFIG_PATH
    normalized = normalize_config(config)
    target_path.parent.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(normalized, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".config_", suffix=".tmp", dir=str(target_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, target_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return normalized
