from __future__ import annotations

import gzip
import tempfile
import unittest
from pathlib import Path

from prrelink.core import (
    OperationCancelled,
    analyze_project,
    build_output_path,
    convert_path_to_mac,
    convert_path_to_windows,
    discover_repath_candidates,
    downgrade_project,
    manual_repath_project,
    process_project,
    RepathCandidate,
    preview_manual_repath_candidates,
    read_prproj_xml,
    read_prproj_xml_with_meta,
    relink_project,
    RootMapping,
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

    def test_xml_entities_round_trip_without_double_escaping(self) -> None:
        xml_in = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" Version="40">
    <FilePath>/Volumes/养丰人3号素材盘/R&amp;D/Editor&apos;s &quot;Cut&quot;/A&#39;B.mov</FilePath>
  </Project>
</PremiereData>
"""
        src = self.create_project("entities.prproj", xml_in)
        win_out = build_output_path(src, "Win")
        relink_project(src, target_platform="windows", config=CONFIG, windows_style="unc", output_path=win_out)
        win_xml = read_prproj_xml(win_out)
        self.assertIn(r"\\100.16.3.249\养丰人3号素材盘\R&amp;D\Editor's &quot;Cut&quot;\A'B.mov", win_xml)
        self.assertNotIn("&amp;apos;", win_xml)
        self.assertNotIn("&amp;quot;", win_xml)

        mac_out = build_output_path(win_out, "Mac")
        relink_project(win_out, target_platform="mac", config=CONFIG, output_path=mac_out)
        mac_xml = read_prproj_xml(mac_out)
        self.assertIn("/Volumes/养丰人3号素材盘/R&amp;D/Editor's &quot;Cut&quot;/A'B.mov", mac_xml)
        self.assertNotIn("&amp;quot;", mac_xml)

    def test_extended_windows_paths_manual_repath(self) -> None:
        ext_xml = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" Version="39">
    <DriveLong>\\\\?\\T:\\超燃青春的合唱\\01_Data\\A001.mov</DriveLong>
    <UncLong>\\\\?\\UNC\\100.16.3.249\\养丰人3号素材盘\\超燃青春的合唱\\01_Data\\A002.mov</UncLong>
  </Project>
</PremiereData>
"""
        src = self.create_project("ext_win.prproj", ext_xml)
        candidates = discover_repath_candidates(
            src,
            media_target_root="/Volumes/R02/超燃青春的合唱/01_Data",
        )
        roots = [c.root for c in candidates]
        self.assertIn(r"T:\超燃青春的合唱\01_Data", roots)
        self.assertIn(r"\\100.16.3.249\养丰人3号素材盘\超燃青春的合唱\01_Data", roots)

        out = build_output_path(src, "ManualRelink")
        report = manual_repath_project(
            src,
            source_root=roots,
            media_target_root="/Volumes/R02/超燃青春的合唱/01_Data",
            output_path=out,
        )
        self.assertEqual(report.changed_paths, 2)
        out_xml = read_prproj_xml(out)
        self.assertIn("/Volumes/R02/超燃青春的合唱/01_Data/A001.mov", out_xml)
        self.assertIn("/Volumes/R02/超燃青春的合唱/01_Data/A002.mov", out_xml)

    def test_convert_path_to_mac_empty_mac_root_and_case_and_longest_prefix(self) -> None:
        mappings = [
            RootMapping(name="EmptyMac", mac_root="", windows_unc_root=r"\\100.16.3.249\EmptyShare", windows_drive_root="E:\\"),
            RootMapping(name="Short", mac_root="/Volumes/NAS", windows_unc_root=r"\\100.16.3.249\NAS", windows_drive_root="Z:\\"),
            RootMapping(name="Specific", mac_root="/Volumes/NAS_Sub", windows_unc_root=r"\\100.16.3.249\NAS\Sub", windows_drive_root="Z:\\Sub"),
        ]
        # mac_root 为空绝不能把路径破坏为 /clip.mov
        val, rw, unm = convert_path_to_mac(r"\\100.16.3.249\EmptyShare\clip.mov", mappings)
        self.assertEqual(val, r"\\100.16.3.249\EmptyShare\clip.mov")
        self.assertIsNone(rw)
        self.assertEqual(unm, r"\\100.16.3.249\EmptyShare")

        # 小写盘符 z:\ 与最长前缀 Z:\Sub 优先匹配
        val2, _, _ = convert_path_to_mac(r"z:\Sub\Shot01.MOV", mappings)
        self.assertEqual(val2, "/Volumes/NAS_Sub/Shot01.MOV")

        val3, _, _ = convert_path_to_mac(r"z:\Other\Shot02.MOV", mappings)
        self.assertEqual(val3, "/Volumes/NAS/Other/Shot02.MOV")

    def test_relink_drive_style_and_users_posix_path(self) -> None:
        custom_cfg = {
            "preferred_windows_style": "drive",
            "root_mappings": [
                {
                    "name": "LocalMac",
                    "mac_root": "/Users/editor/Projects",
                    "windows_unc_root": "",
                    "windows_drive_root": "P:\\",
                }
            ],
        }
        xml_in = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" Version="40">
    <FilePath>/Users/editor/Projects/Show/01_Data/A001.mov</FilePath>
  </Project>
</PremiereData>
"""
        src = self.create_project("local_mac.prproj", xml_in)
        out = build_output_path(src, "Win")
        report = relink_project(src, target_platform="windows", config=custom_cfg, windows_style="drive", output_path=out)
        self.assertEqual(report.changed_paths, 1)
        self.assertIn(r"P:\Show\01_Data\A001.mov", read_prproj_xml(out))

    def test_plain_xml_with_utf8_bom_preserved(self) -> None:
        plain_path = Path(self.temp_dir.name) / "plain_bom.prproj"
        plain_path.write_bytes(b"\xef\xbb\xbf" + SAMPLE_XML.encode("utf-8"))

        analysis = analyze_project(plain_path, CONFIG)
        self.assertFalse(analysis.gzip_valid)
        self.assertTrue(analysis.xml_valid)
        self.assertEqual(analysis.project_schema_version, "39")

        out = build_output_path(plain_path, "Win")
        report = relink_project(plain_path, target_platform="windows", config=CONFIG, windows_style="drive", output_path=out)
        self.assertEqual(report.changed_paths, 3)
        xml_out, is_gzip = read_prproj_xml_with_meta(out)
        self.assertFalse(is_gzip)
        self.assertIn(r"Z:\项目\工程\test.prproj", xml_out)

    def test_downgrade_reordered_attributes_dynamic_warning_and_new_targets(self) -> None:
        reordered_xml = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project Version="42" ClassID="62ad66dd-0dcd-42da-a660-6d8fbde94876" ObjectID="1">
    <Other>ok</Other>
  </Project>
</PremiereData>
"""
        src = self.create_project("reordered.prproj", reordered_xml)
        out = build_output_path(src, "PR2023")
        report = downgrade_project(src, "PR2023", output_path=out)
        self.assertEqual(report.project_version_before, "42")
        self.assertEqual(report.project_version_after, "41")
        self.assertIn('Version="41"', read_prproj_xml(out))
        self.assertTrue(any("PR2023" in w for w in report.warnings))
        self.assertFalse(any("Premiere Pro 2020" in w for w in report.warnings))

    def test_discover_candidates_no_double_count_and_same_target_preview(self) -> None:
        dup_xml = """<?xml version="1.0" encoding="UTF-8" ?>
<PremiereData Version="3">
  <Project ObjectID="1" Version="39">
    <FilePath>/Volumes/NAS/Demo/Demo/01_Data/A001.mov</FilePath>
  </Project>
</PremiereData>
"""
        src = self.create_project("dup.prproj", dup_xml)
        cands = discover_repath_candidates(src, media_target_root="/Volumes/NAS/Demo/Demo/01_Data")
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].count, 1)

        previews = preview_manual_repath_candidates(cands, "/Volumes/NAS/Demo/Demo/01_Data", None)
        self.assertEqual(previews[0].status, "保持不变")
        self.assertFalse(previews[0].safe_to_apply)

    def test_process_project_chained_in_memory_and_cancel(self) -> None:
        out_dir = Path(self.temp_dir.name) / "out"
        out_path, reports = process_project(
            self.project_path,
            path_mode="preset",
            platform_target="windows",
            version_target="PR2020",
            config=CONFIG,
            windows_style="unc",
            output_dir=out_dir,
        )
        self.assertEqual(out_path.parent, out_dir)
        self.assertEqual(len(reports), 2)
        self.assertEqual(reports[0].changed_paths, 3)
        self.assertEqual(reports[1].project_version_after, "38")
        xml = read_prproj_xml(out_path)
        self.assertIn(r"\\100.16.3.249\养丰人3号素材盘\项目\素材\A001.mov", xml)
        self.assertIn('Version="38"', xml)

        with self.assertRaises(OperationCancelled):
            process_project(
                self.project_path,
                path_mode="preset",
                platform_target="windows",
                config=CONFIG,
                should_cancel=lambda: True,
            )


if __name__ == "__main__":
    unittest.main()
