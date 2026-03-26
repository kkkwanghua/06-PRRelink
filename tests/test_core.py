from __future__ import annotations

import gzip
import tempfile
import unittest
from pathlib import Path

from prrelink.core import (
    analyze_project,
    build_output_path,
    discover_repath_candidates,
    downgrade_project,
    manual_repath_project,
    RepathCandidate,
    preview_manual_repath_candidates,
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

MANUAL_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="39">
    <FilePath>/Volumes/旧NAS/项目库/超燃青春的合唱/02_剪辑目录/主工程.prproj</FilePath>
    <ActualMediaFilePath>/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data/A001.mov</ActualMediaFilePath>
    <OtherProject>/Volumes/旧NAS/项目库/别的项目/01_Data/B001.mov</OtherProject>
    <WindowsPath>\\\\old-server\\Projects\\超燃青春的合唱\\01_Data\\A002.mov</WindowsPath>
  </Project>
</PremiereData>
"""

MANUAL_MULTI_ROOT_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="39">
    <ProjectPath>/Volumes/养丰人3号工程盘/超燃青春的合唱/02_剪辑目录/工程.prproj</ProjectPath>
    <MediaPath>/Volumes/养丰人3号素材盘/超燃青春的合唱/01_Data/A001.MXF</MediaPath>
    <ProxyPath>/Volumes/R02/超燃青春的合唱/代理/A001.MOV</ProxyPath>
  </Project>
</PremiereData>
"""

MANUAL_R02_MERGE_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" Version="39">
    <ProjectPath>/Volumes/养丰人1号工程盘/超燃青春的合唱/02_剪辑目录/工程.prproj</ProjectPath>
    <MediaA>/Volumes/养丰人1号素材盘/超燃青春的合唱/01_Data/A001.MXF</MediaA>
    <MediaB>/Volumes/养丰人3号素材盘/超燃青春的合唱/01_Data/B001.MXF</MediaB>
    <ProxyPath>/Volumes/R02/超燃青春的合唱/代理/A001.MOV</ProxyPath>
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

REAL_MAPPING_CONFIG = {
    "preferred_windows_style": "drive",
    "root_mappings": [
        {
            "name": "养丰人3号工程盘",
            "mac_root": "/Volumes/养丰人3号工程盘",
            "windows_unc_root": "\\\\100.16.3.249\\养丰人3号工程盘",
            "windows_drive_root": "T:\\",
        },
        {
            "name": "养丰人3号素材盘",
            "mac_root": "/Volumes/养丰人3号素材盘",
            "windows_unc_root": "\\\\100.16.3.249\\养丰人3号素材盘",
            "windows_drive_root": "U:\\",
        },
        {
            "name": "R02",
            "mac_root": "/Volumes/R02",
            "windows_unc_root": "",
            "windows_drive_root": "",
        },
        {
            "name": "yfr工程盘",
            "mac_root": "/Volumes/yfr工程盘",
            "windows_unc_root": "\\\\172.16.177.31\\yfr工程盘",
            "windows_drive_root": "W:\\",
        },
        {
            "name": "yfr素材盘",
            "mac_root": "/Volumes/yfr素材盘",
            "windows_unc_root": "\\\\172.16.177.31\\yfr素材盘",
            "windows_drive_root": "X:\\",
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

    def create_project(self, name: str, xml_text: str) -> Path:
        path = Path(self.temp_dir.name) / name
        with gzip.open(path, "wb", compresslevel=9) as fh:
            fh.write(xml_text.encode("utf-8"))
        return path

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

    def test_discover_repath_candidates_returns_ranked_candidates(self) -> None:
        project_path = self.create_project("manual.prproj", MANUAL_XML)
        candidates = discover_repath_candidates(
            project_path,
            media_target_root="/Volumes/新NAS/归档/超燃青春的合唱/01_Data",
            project_target_root="/Volumes/新NAS/归档/超燃青春的合唱/02_剪辑目录",
        )
        roots = {candidate.root for candidate in candidates}
        self.assertIn("/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data", roots)
        self.assertIn("/Volumes/旧NAS/项目库/超燃青春的合唱/02_剪辑目录", roots)
        self.assertIn(r"\\old-server\Projects\超燃青春的合唱\01_Data", roots)

    def test_manual_repath_project_rewrites_only_selected_root_supported_paths(self) -> None:
        project_path = self.create_project("manual.prproj", MANUAL_XML)
        output = build_output_path(project_path, "ManualRelink")
        report = manual_repath_project(
            project_path,
            source_root="/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data",
            media_target_root="/Volumes/新NAS/归档/超燃青春的合唱/01_Data",
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 1)
        self.assertIn("/Volumes/旧NAS/项目库/超燃青春的合唱/02_剪辑目录/主工程.prproj", xml)
        self.assertIn("/Volumes/新NAS/归档/超燃青春的合唱/01_Data/A001.mov", xml)
        self.assertIn("/Volumes/旧NAS/项目库/别的项目/01_Data/B001.mov", xml)
        self.assertIn(r"\\old-server\Projects\超燃青春的合唱\01_Data\A002.mov", xml)

    def test_manual_repath_project_supports_cross_platform_target(self) -> None:
        project_path = self.create_project("manual.prproj", MANUAL_XML)
        output = build_output_path(project_path, "ManualRelink")
        report = manual_repath_project(
            project_path,
            source_root="/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data",
            media_target_root=r"\\new-server\Archive\超燃青春的合唱\01_Data",
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 1)
        self.assertIn(r"\\new-server\Archive\超燃青春的合唱\01_Data\A001.mov", xml)
        self.assertIn("/Volumes/旧NAS/项目库/超燃青春的合唱/02_剪辑目录/主工程.prproj", xml)

    def test_manual_repath_project_supports_multiple_selected_roots(self) -> None:
        project_path = self.create_project("manual.prproj", MANUAL_XML)
        output = build_output_path(project_path, "ManualRelink")
        report = manual_repath_project(
            project_path,
            source_root=[
                "/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data",
                r"\\old-server\Projects\超燃青春的合唱\01_Data",
            ],
            media_target_root=r"\\new-server\Archive\超燃青春的合唱\01_Data",
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 2)
        self.assertEqual(
            report.selected_source_roots,
            [
                "/Volumes/旧NAS/项目库/超燃青春的合唱/01_Data",
                r"\\old-server\Projects\超燃青春的合唱\01_Data",
            ],
        )
        self.assertIn(r"\\new-server\Archive\超燃青春的合唱\01_Data\A001.mov", xml)
        self.assertIn(r"\\new-server\Archive\超燃青春的合唱\01_Data\A002.mov</WindowsPath>", xml)
        self.assertIn("/Volumes/旧NAS/项目库/超燃青春的合唱/02_剪辑目录/主工程.prproj", xml)

    def test_manual_repath_project_merges_selected_media_roots_to_target_project(self) -> None:
        project_path = self.create_project("manual_multi.prproj", MANUAL_MULTI_ROOT_XML)
        output = build_output_path(project_path, "ManualRelink")
        report = manual_repath_project(
            project_path,
            source_root=[
                "/Volumes/养丰人3号工程盘/超燃青春的合唱/02_剪辑目录",
                "/Volumes/养丰人3号素材盘/超燃青春的合唱/01_Data",
            ],
            media_target_root="/Volumes/R02/超燃青春的合唱/01_Data",
            project_target_root="/Volumes/R02/超燃青春的合唱/02_剪辑目录",
            config=REAL_MAPPING_CONFIG,
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 2)
        self.assertIn("/Volumes/R02/超燃青春的合唱/02_剪辑目录/工程.prproj", xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/01_Data/A001.MXF", xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/代理/A001.MOV", xml)
        self.assertFalse(report.unmatched_roots)

    def test_manual_repath_project_merges_yfr_1_and_3_media_to_r02(self) -> None:
        project_path = self.create_project("manual_r02_merge.prproj", MANUAL_R02_MERGE_XML)
        output = build_output_path(project_path, "ManualRelink")
        report = manual_repath_project(
            project_path,
            source_root=[
                "/Volumes/养丰人1号素材盘/超燃青春的合唱/01_Data",
                "/Volumes/养丰人3号素材盘/超燃青春的合唱/01_Data",
            ],
            media_target_root="/Volumes/R02/超燃青春的合唱/01_Data",
            config=REAL_MAPPING_CONFIG,
            output_path=output,
        )
        xml = read_prproj_xml(output)
        self.assertEqual(report.changed_paths, 2)
        self.assertIn("/Volumes/养丰人1号工程盘/超燃青春的合唱/02_剪辑目录/工程.prproj", xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/01_Data/A001.MXF", xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/01_Data/B001.MXF", xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/代理/A001.MOV", xml)

    def test_preview_manual_repath_candidates_shows_before_after_pairs(self) -> None:
        candidates = [
            RepathCandidate(root="/Volumes/养丰人3号工程盘/超燃青春的合唱/02_剪辑目录", count=10, path_style="mac"),
            RepathCandidate(root="/Volumes/养丰人3号素材盘/超燃青春的合唱/01_Data", count=20, path_style="mac"),
        ]
        previews = preview_manual_repath_candidates(
            candidates,
            "/Volumes/R02/超燃青春的合唱/01_Data",
            "/Volumes/R02/超燃青春的合唱/02_剪辑目录",
            REAL_MAPPING_CONFIG,
        )
        self.assertEqual(previews[0].target_root, "/Volumes/R02/超燃青春的合唱/02_剪辑目录")
        self.assertEqual(previews[0].status, "将修改")
        self.assertEqual(previews[1].target_root, "/Volumes/R02/超燃青春的合唱/01_Data")
        self.assertEqual(previews[1].status, "将修改")


if __name__ == "__main__":
    unittest.main()
