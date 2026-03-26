from __future__ import annotations

import unittest

from prrelink.config import _merge_defaults


class ConfigTests(unittest.TestCase):
    def test_merge_defaults_preserves_existing_values_and_adds_new_defaults(self) -> None:
        loaded = {
            "preferred_windows_style": "drive",
            "root_mappings": [
                {
                    "name": "养丰人3号工程盘",
                    "mac_root": "/Volumes/养丰人3号工程盘",
                    "windows_unc_root": r"\\100.16.3.249\养丰人3号工程盘",
                    "windows_drive_root": "",
                },
                {
                    "name": "自定义盘",
                    "mac_root": "/Volumes/自定义盘",
                    "windows_unc_root": "",
                    "windows_drive_root": r"Q:\\",
                },
            ],
        }

        merged = _merge_defaults(loaded)
        by_name = {item["name"]: item for item in merged["root_mappings"]}

        self.assertEqual(merged["preferred_windows_style"], "drive")
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_drive_root"], r"T:\\")
        self.assertIn("养丰人音乐音效", by_name)
        self.assertIn("养丰人1号素材盘", by_name)
        self.assertEqual(by_name["自定义盘"]["windows_drive_root"], r"Q:\\")

    def test_merge_defaults_keeps_manual_override_when_value_is_present(self) -> None:
        loaded = {
            "root_mappings": [
                {
                    "name": "养丰人3号工程盘",
                    "mac_root": "/Volumes/我的工程盘",
                    "windows_unc_root": r"\\custom-server\我的工程盘",
                    "windows_drive_root": r"M:\\",
                }
            ]
        }

        merged = _merge_defaults(loaded)
        by_name = {item["name"]: item for item in merged["root_mappings"]}

        self.assertEqual(by_name["养丰人3号工程盘"]["mac_root"], "/Volumes/我的工程盘")
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_unc_root"], r"\\custom-server\我的工程盘")
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_drive_root"], r"M:\\")


if __name__ == "__main__":
    unittest.main()
