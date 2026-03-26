from __future__ import annotations

DEFAULT_CONFIG = {
    "preferred_windows_style": "drive",
    "root_mappings": [
        {
            "name": "养丰人3号工程盘",
            "mac_root": "/Volumes/养丰人3号工程盘",
            "windows_unc_root": r"\\100.16.3.249\养丰人3号工程盘",
            "windows_drive_root": r"T:\\",
        },
        {
            "name": "养丰人3号素材盘",
            "mac_root": "/Volumes/养丰人3号素材盘",
            "windows_unc_root": r"\\100.16.3.249\养丰人3号素材盘",
            "windows_drive_root": r"U:\\",
        },
        {
            "name": "养丰人音乐音效",
            "mac_root": "/Volumes/养丰人音乐音效",
            "windows_unc_root": r"\\172.16.177.32\养丰人音乐音效",
            "windows_drive_root": r"V:\\",
        },
        {
            "name": "yfr工程盘",
            "mac_root": "/Volumes/yfr工程盘",
            "windows_unc_root": r"\\172.16.177.31\yfr工程盘",
            "windows_drive_root": r"W:\\",
        },
        {
            "name": "yfr素材盘",
            "mac_root": "/Volumes/yfr素材盘",
            "windows_unc_root": r"\\172.16.177.31\yfr素材盘",
            "windows_drive_root": r"X:\\",
        },
        {
            "name": "养丰人1号工程盘",
            "mac_root": "/Volumes/养丰人1号工程盘",
            "windows_unc_root": r"\\172.16.177.32\养丰人1号工程盘",
            "windows_drive_root": r"Y:\\",
        },
        {
            "name": "养丰人1号素材盘",
            "mac_root": "/Volumes/养丰人1号素材盘",
            "windows_unc_root": r"\\172.16.177.32\养丰人1号素材盘",
            "windows_drive_root": r"Z:\\",
        },
        {
            "name": "R02",
            "mac_root": "/Volumes/R02",
            "windows_unc_root": "",
            "windows_drive_root": "",
        },
    ],
}


DOWNGRADE_RULES = {
    "PR2019": {
        "description": (
            "Best-effort version rewrite for Premiere Pro 2019. "
            "This lowers the main project schema gate to the known PR2019 "
            "project version and strips configured high-version-only nodes "
            "when present."
        ),
        "project_version": "37",
        "remove_tag_patterns": [],
        "text_replacements": [],
    },
    "PR2020": {
        "description": (
            "Best-effort version rewrite for Premiere Pro 2020. "
            "This lowers the main project schema gate to the known PR2020 "
            "project version and strips configured high-version-only nodes "
            "when present."
        ),
        "project_version": "38",
        "remove_tag_patterns": [],
        "text_replacements": [],
    },
    "PR2021": {
        "description": (
            "Best-effort version rewrite for Premiere Pro 2021. "
            "This lowers the main project schema gate to the known PR2021 "
            "project version and strips configured high-version-only nodes "
            "when present."
        ),
        "project_version": "39",
        "remove_tag_patterns": [],
        "text_replacements": [],
    },
    "PR2022": {
        "description": (
            "Best-effort version rewrite for Premiere Pro 2022. "
            "This lowers the main project schema gate to the known PR2022 "
            "project version and strips configured high-version-only nodes "
            "when present."
        ),
        "project_version": "40",
        "remove_tag_patterns": [],
        "text_replacements": [],
    },
}
