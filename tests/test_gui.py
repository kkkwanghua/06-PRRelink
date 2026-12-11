from __future__ import annotations

import ctypes
import sys
import unittest

from prrelink.core import OperationReport, RepathCandidate, RepathPreview
from prrelink.gui import (
    PRRelinkApp,
    filter_prproj_paths,
    format_report_lines,
    normalize_dropped_path,
    parse_drop_file_list,
)


class _DummyTree:
    """无 Tk 依赖的最小 Treeview 桩对象，用于验证候选刷新不越界与选中保持。"""

    def __init__(self) -> None:
        self._items: dict[str, tuple] = {}
        self._selection: list[str] = []

    def get_children(self) -> tuple[str, ...]:
        return tuple(self._items.keys())

    def delete(self, item: str) -> None:
        self._items.pop(item, None)
        self._selection = [s for s in self._selection if s != item]

    def insert(self, _parent: str, _index: str, *, iid: str, values: tuple) -> None:
        self._items[iid] = values

    def selection(self) -> tuple[str, ...]:
        return tuple(self._selection)

    def selection_set(self, *items: str) -> None:
        self._selection = [i for i in items if i in self._items]


class _DummyVar:
    def __init__(self) -> None:
        self.value = ""

    def set(self, v: str) -> None:
        self.value = v

    def get(self) -> str:
        return self.value


class GuiHelpersTests(unittest.TestCase):
    def test_parse_drop_file_list_supports_tcl_list_with_spaces(self) -> None:
        raw = "{/tmp/A.prproj} {/tmp/with space/B.prproj}"
        self.assertEqual(
            parse_drop_file_list(raw),
            ("/tmp/A.prproj", "/tmp/with space/B.prproj"),
        )

    def test_normalize_dropped_path_supports_file_urls(self) -> None:
        self.assertEqual(
            normalize_dropped_path("file:///Users/admin/Test%20Folder/demo.prproj"),
            "/Users/admin/Test Folder/demo.prproj",
        )

    def test_filter_prproj_paths_ignores_other_files(self) -> None:
        paths = (
            "/tmp/A.prproj",
            "/tmp/B.txt",
            "/tmp/C.PRPROJ",
        )
        self.assertEqual(
            filter_prproj_paths(paths),
            ("/tmp/A.prproj", "/tmp/C.PRPROJ"),
        )

    def test_format_report_lines_includes_counts_unmatched_and_warnings(self) -> None:
        reports = [
            OperationReport(
                source_path="/in/a.prproj",
                output_path="/in/a_Win_PR2022.prproj",
                operation="relink:windows",
                changed_paths=12,
                unchanged_paths=3,
                path_mode="preset",
                rewritten_roots={"/Volumes/NAS -> Z:\\": 12},
                unmatched_roots={"/Volumes/Other": 3},
                warnings=["存在 1 个未配置的根目录路径，已保持原样。"],
            ),
            OperationReport(
                source_path="/in/a.prproj",
                output_path="/in/a_Win_PR2022.prproj",
                operation="downgrade:PR2022",
                changed_paths=1,
                unchanged_paths=0,
                path_mode="version",
                project_version_before="42",
                project_version_after="40",
                warnings=["仅改写版本门槛，并非严格无损降级。"],
            ),
        ]
        joined = "\n".join(format_report_lines(reports))
        self.assertIn("改写 12 处", joined)
        self.assertIn("/Volumes/Other(3)", joined)
        self.assertIn("42 -> 40", joined)
        self.assertIn("[警告]", joined)

    def test_apply_manual_candidates_shrinking_list_no_index_error(self) -> None:
        # 构造最小桩实例验证修复前的 IndexError 回归
        app = object.__new__(PRRelinkApp)
        app.manual_candidate_tree = _DummyTree()
        app.manual_sel_summary_var = _DummyVar()
        app.manual_candidates = []
        app.manual_candidate_previews = []
        app._manual_user_cleared = False
        logs: list[str] = []
        app.log = logs.append  # type: ignore[method-assign]

        c1 = [
            RepathCandidate("/Volumes/A/Show/01_Data", 5, "mac"),
            RepathCandidate("/Volumes/B/Show/01_Data", 4, "mac"),
            RepathCandidate("/Volumes/C/Show/01_Data", 3, "mac"),
        ]
        p1 = [RepathPreview(c.root, "/Volumes/Dst/Show/01_Data", c.count, "mac", "将修改", True) for c in c1]
        app._apply_manual_candidates_result(c1, p1, "/Volumes/Dst/Show/01_Data", "")
        # 仅选中最后一项（索引 2）
        app.manual_candidate_tree.selection_set("2")

        # 缩短候选列表为 1 项（保留原第 3 项 C）：不应抛 IndexError 且应保留选中 C
        c2 = [RepathCandidate("/Volumes/C/Show/01_Data", 3, "mac")]
        p2 = [RepathPreview(c2[0].root, "/Volumes/Dst/Show/01_Data", 3, "mac", "将修改", True)]
        app._apply_manual_candidates_result(c2, p2, "/Volumes/Dst/Show/01_Data", "")
        self.assertEqual([c.root for c in app.get_selected_manual_candidates()], ["/Volumes/C/Show/01_Data"])

        # 用户显式清空选择后，再次刷新不应自动重新全选
        app.manual_candidate_tree.selection_set()
        app._manual_user_cleared = True
        app._apply_manual_candidates_result(c2, p2, "/Volumes/Dst/Show/01_Data", "")
        self.assertEqual(app.get_selected_manual_candidates(), [])

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_native_mac_drop_target_ctypes_signatures(self) -> None:
        from prrelink import drop_target

        objc = drop_target._load()
        self.assertEqual(objc.objc_getProtocol.restype, ctypes.c_void_p)
        self.assertEqual(objc.objc_getProtocol.argtypes, [ctypes.c_char_p])
        self.assertTrue(objc.objc_getProtocol(b"NSDraggingDestination"))
        self.assertTrue(drop_target._build_class())


if __name__ == "__main__":
    unittest.main()
