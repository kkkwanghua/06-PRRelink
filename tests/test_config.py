from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from prrelink.config import _merge_defaults, default_config, load_config, save_config


class ConfigTests(unittest.TestCase):
    def test_default_drive_roots_have_single_backslash(self) -> None:
        cfg = default_config()
        by_name = {item["name"]: item for item in cfg["root_mappings"]}
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_drive_root"], "T:\\")
        self.assertEqual(by_name["养丰人1号素材盘"]["windows_drive_root"], "Z:\\")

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
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_drive_root"], "T:\\")
        self.assertIn("养丰人音乐音效", by_name)
        self.assertIn("养丰人1号素材盘", by_name)
        # 历史双反斜杠自动清理为单反斜杠
        self.assertEqual(by_name["自定义盘"]["windows_drive_root"], "Q:\\")

    def test_merge_defaults_keeps_manual_override_when_value_is_present(self) -> None:
        loaded = {
            "root_mappings": [
                {
                    "name": "养丰人3号工程盘",
                    "mac_root": "/Volumes/我的工程盘",
                    "windows_unc_root": r"\\custom-server\我的工程盘",
                    "windows_drive_root": "M:\\",
                }
            ]
        }

        merged = _merge_defaults(loaded)
        by_name = {item["name"]: item for item in merged["root_mappings"]}

        self.assertEqual(by_name["养丰人3号工程盘"]["mac_root"], "/Volumes/我的工程盘")
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_unc_root"], r"\\custom-server\我的工程盘")
        self.assertEqual(by_name["养丰人3号工程盘"]["windows_drive_root"], "M:\\")

    def test_save_and_load_respects_deleted_defaults_and_cleared_fields(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            edited = {
                "preferred_windows_style": "unc",
                "root_mappings": [
                    {
                        "name": "养丰人3号工程盘",
                        "mac_root": "/Volumes/养丰人3号工程盘",
                        "windows_unc_root": r"\\100.16.3.249\养丰人3号工程盘",
                        "windows_drive_root": "",  # 故意清空盘符
                    }
                ],
            }
            saved = save_config(edited, config_path=cfg_path)
            reloaded = load_config(config_path=cfg_path)

            self.assertEqual(saved, reloaded)
            self.assertEqual(reloaded["preferred_windows_style"], "unc")
            self.assertEqual(len(reloaded["root_mappings"]), 1)
            self.assertEqual(reloaded["root_mappings"][0]["windows_drive_root"], "")

    def test_load_corrupt_json_falls_back_to_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.write_text("{broken json", encoding="utf-8")
            loaded = load_config(config_path=cfg_path)
            self.assertEqual(loaded["root_mappings"], default_config()["root_mappings"])


if __name__ == "__main__":
    unittest.main()
