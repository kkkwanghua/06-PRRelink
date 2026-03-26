from __future__ import annotations

import unittest

from prrelink.gui import filter_prproj_paths, normalize_dropped_path, parse_drop_file_list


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


if __name__ == "__main__":
    unittest.main()
