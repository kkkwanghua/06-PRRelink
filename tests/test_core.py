from __future__ import annotations

import gzip
import tempfile
import unittest
from pathlib import Path

from prrelink.core import (
    analyze_project,
    build_output_path,
    downgrade_project,
    read_prproj_xml,
    relink_project,
)


SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="39">
    <project.settings.lastknowngoodprojectpath>/Volumes/养丰人3号工程盘/项目/工程/test.prproj</project.settings.lastknowngoodprojectpath>
    <FilePath>/Volumes/养丰人3号素材盘/项目/素材/A001.mov</FilePath>
    <ActualMediaFilePath>/Volumes/R02/项目/代理/A001.mov</ActualMediaFilePath>
    <WindowsPath>\\\\100.16.3.249\\养丰人3号工程盘\\项目\\工程\\test.prproj</WindowsPath>
    <DrivePath>Z:\\项目\\工程\\test.prproj</DrivePath>
    <Other>unchanged</Other>
  </Project>
</PremiereData>
"""


CONFIG = {
    "preferred_windows_style": "unc",
    "root_mappings": [
        {
            "name": "工程盘",
            "mac_root": "/Volumes/养丰人3号工程盘",
            "windows_unc_root": "\\\\100.16.3.249\\养丰人3号工程盘",
            "windows_drive_root": "Z:\\",
        },
        {
            "name": "素材盘",
            "mac_root": "/Volumes/养丰人3号素材盘",
            "windows_unc_root": "\\\\100.16.3.249\\养丰人3号素材盘",
            "windows_drive_root": "Y:\\",
        },
        {
            "name": "R02",
            "mac_root": "/Volumes/R02",
            "windows_unc_root": "\\\\100.16.3.249\\R02",
            "windows_drive_root": "R:\\",
        },
    ],
}


class CoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.project_path = Path(self.temp_dir.name) / "sample.prproj"
        with gzip.open(self.project_path, "wb", compresslevel=9) as fh:
            fh.write(SAMPLE_XML.encode("utf-8"))

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_analyze_project_detects_versions_and_roots(self) -> None:
        report = analyze_project(self.project_path, CONFIG)
        self.assertEqual(report.container_version, "3")
        self.assertEqual(report.project_schema_version, "39")
        self.assertIn("/Volumes/养丰人3号工程盘", report.detected_roots)
        self.assertIn("\\\\100.16.3.249\\养丰人3号工程盘", report.detected_roots)
        self.assertIn("Z:\\", report.detected_roots)

    def test_relink_project_to_windows_unc(self) -> None:
        output = build_output_path(self.project_path, "Win")
        report = relink_project(
            self.project_path,
            target_platform="windows",
            config=CONFIG,
            windows_style="unc",
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 3)
        self.assertIn(r"\\100.16.3.249\养丰人3号工程盘\项目\工程\test.prproj", xml)
        self.assertIn(r"\\100.16.3.249\养丰人3号素材盘\项目\素材\A001.mov", xml)
        self.assertIn(r"\\100.16.3.249\R02\项目\代理\A001.mov", xml)

    def test_relink_project_to_mac(self) -> None:
        output = build_output_path(self.project_path, "Mac")
        report = relink_project(
            self.project_path,
            target_platform="mac",
            config=CONFIG,
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 2)
        self.assertIn("/Volumes/养丰人3号工程盘/项目/工程/test.prproj", xml)
        self.assertIn("/Volumes/养丰人3号工程盘/项目/工程/test.prproj</DrivePath>", xml)

    def test_downgrade_project_updates_main_project_version(self) -> None:
        output = build_output_path(self.project_path, "PR2020")
        report = downgrade_project(self.project_path, "PR2020", output_path=output)
        xml = read_prproj_xml(output)
        self.assertEqual(report.project_version_before, "39")
        self.assertEqual(report.project_version_after, "38")
        self.assertIn('<Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="38">', xml)

    def test_downgrade_project_supports_multiple_targets(self) -> None:
        cases = {
            "PR2019": "37",
            "PR2021": "39",
            "PR2022": "40",
        }
        for target, expected_version in cases.items():
            with self.subTest(target=target):
                output = build_output_path(self.project_path, target)
                report = downgrade_project(self.project_path, target, output_path=output)
                xml = read_prproj_xml(output)
                self.assertEqual(report.project_version_after, expected_version)
                self.assertIn(
                    f'<Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="{expected_version}">',
                    xml,
                )


if __name__ == "__main__":
    unittest.main()
