from __future__ import annotations

import copy
import os
import queue
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from urllib.parse import unquote, urlparse
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .config import default_config, load_config, save_config
from .core import (
    OperationCancelled,
    OperationReport,
    RepathCandidate,
    RepathPreview,
    build_mappings,
    discover_repath_candidates,
    get_supported_downgrade_targets,
    preview_manual_repath_candidates,
    process_project,
)
from .version import __version__


PATH_MODE_OPTIONS = {
    "none": "不切换",
    "preset": "预设切换",
    "manual": "手动切换",
}

PLATFORM_OPTIONS = {
    "windows": "切换到 Windows",
    "mac": "切换到 macOS",
}


def _open_in_file_manager(path: str | Path) -> bool:
    target = Path(path)
    if target.is_file():
        target = target.parent
    if not target.exists():
        return False
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        elif sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True
    except Exception:
        return False


def normalize_dropped_path(raw_path: str) -> str:
    value = raw_path.strip()
    if not value:
        return ""
    if value.startswith("file://"):
        parsed = urlparse(value)
        path = unquote(parsed.path)
        if parsed.netloc and parsed.netloc != "localhost":
            path = f"//{parsed.netloc}{path}"
        if len(path) >= 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        value = path
    return value


def _split_tcl_brace_list(raw_data: str) -> tuple[str, ...]:
    """纯 Python 解析 Tcl 花括号/空格分隔路径列表，不依赖创建额外 tk.Tcl() 解释器。"""
    items: list[str] = []
    i = 0
    n = len(raw_data)
    while i < n:
        while i < n and raw_data[i].isspace():
            i += 1
        if i >= n:
            break
        if raw_data[i] == "{":
            depth = 1
            start = i + 1
            i += 1
            while i < n and depth > 0:
                if raw_data[i] == "{":
                    depth += 1
                elif raw_data[i] == "}":
                    depth -= 1
                i += 1
            items.append(raw_data[start : i - 1] if depth == 0 else raw_data[start:i])
        else:
            start = i
            while i < n and not raw_data[i].isspace():
                i += 1
            items.append(raw_data[start:i])
    return tuple(items)


def parse_drop_file_list(raw_data: str, tk_inst: tk.Misc | None = None) -> tuple[str, ...]:
    if not raw_data.strip():
        return ()
    items: tuple[str, ...]
    if tk_inst is not None:
        try:
            items = tuple(tk_inst.tk.splitlist(raw_data))
        except tk.TclError:
            items = _split_tcl_brace_list(raw_data)
    else:
        items = _split_tcl_brace_list(raw_data)
    normalized = []
    for item in items:
        path = normalize_dropped_path(str(item))
        if path:
            normalized.append(path)
    return tuple(normalized)


def filter_prproj_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(path for path in paths if Path(path).suffix.lower() == ".prproj")


def format_report_lines(reports: list[OperationReport]) -> list[str]:
    """将每步 OperationReport 格式化为可读日志行（包含变更数、未匹配根与警告）。"""
    lines: list[str] = []
    for rep in reports:
        if rep.path_mode in {"preset", "manual"}:
            lines.append(
                f"    · {rep.operation}: 改写 {rep.changed_paths} 处，未变更 {rep.unchanged_paths} 处"
            )
            for pair, cnt in sorted(rep.rewritten_roots.items(), key=lambda x: (-x[1], x[0])):
                lines.append(f"      - {pair} ({cnt})")
            if rep.unmatched_roots:
                unmatched_str = ", ".join(
                    f"{root}({cnt})"
                    for root, cnt in sorted(rep.unmatched_roots.items(), key=lambda x: (-x[1], x[0]))
                )
                lines.append(f"      ! 未配置根路径: {unmatched_str}")
        elif rep.path_mode == "version":
            lines.append(
                f"    · {rep.operation}: schema 版本 {rep.project_version_before or '?'} -> "
                f"{rep.project_version_after or '?'}"
            )
        for warn in rep.warnings:
            lines.append(f"      [警告] {warn}")
    return lines


class MappingFormDialog(tk.Toplevel):
    """单窗口表单编辑映射（替代 4 次连续弹窗）。"""

    def __init__(self, master: tk.Misc, title: str, initial: dict | None = None) -> None:
        super().__init__(master)
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.result: dict | None = None

        initial = initial or {}
        self.name_var = tk.StringVar(value=initial.get("name", ""))
        self.mac_var = tk.StringVar(value=initial.get("mac_root", ""))
        self.unc_var = tk.StringVar(value=initial.get("windows_unc_root", ""))
        self.drive_var = tk.StringVar(value=initial.get("windows_drive_root", ""))

        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)

        rows = [
            ("映射名称", self.name_var, "例如 养丰人3号工程盘"),
            ("macOS 根", self.mac_var, "例如 /Volumes/养丰人3号工程盘"),
            ("Windows UNC/IP 根", self.unc_var, r"例如 \\100.16.3.249\养丰人3号工程盘"),
            ("Windows 盘符根", self.drive_var, "例如 T:\\"),
        ]
        for idx, (label, var, hint) in enumerate(rows):
            ttk.Label(body, text=label).grid(row=idx * 2, column=0, sticky="w", pady=(4, 0))
            entry = ttk.Entry(body, textvariable=var, width=54)
            entry.grid(row=idx * 2, column=1, sticky="ew", padx=(10, 0), pady=(4, 0))
            ttk.Label(body, text=hint, foreground="#777").grid(
                row=idx * 2 + 1, column=1, sticky="w", padx=(10, 0), pady=(0, 4)
            )
            if idx == 0:
                entry.focus_set()

        btn_row = ttk.Frame(body)
        btn_row.grid(row=len(rows) * 2, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(btn_row, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(btn_row, text="确定", command=self._on_ok).pack(side="right", padx=(0, 8))

        self.bind("<Return>", lambda _e: self._on_ok())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.wait_window(self)

    def _on_ok(self) -> None:
        item = {
            "name": self.name_var.get().strip(),
            "mac_root": self.mac_var.get().strip(),
            "windows_unc_root": self.unc_var.get().strip(),
            "windows_drive_root": self.drive_var.get().strip(),
        }
        if not any(item.values()):
            messagebox.showwarning("提示", "请至少填写一项映射信息。", parent=self)
            return
        self.result = item
        self.destroy()


class MappingEditor(tk.Toplevel):
    def __init__(self, master: tk.Misc, config: dict, on_save, on_close=None) -> None:
        super().__init__(master)
        self.title("PRRelink 设置")
        self.geometry("980x440")
        self.minsize(760, 360)
        self.resizable(True, True)
        self.transient(master)
        self.config_data = copy.deepcopy(config)
        self.on_save = on_save
        self._on_close_cb = on_close
        self.protocol("WM_DELETE_WINDOW", self._close)

        style_frame = ttk.Frame(self, padding=12)
        style_frame.pack(fill="x")

        ttk.Label(style_frame, text="Windows 默认输出风格").pack(side="left")
        self.win_style = tk.StringVar(value=self.config_data.get("preferred_windows_style", "drive"))
        ttk.Radiobutton(style_frame, text="UNC / IP", variable=self.win_style, value="unc").pack(side="left", padx=(12, 0))
        ttk.Radiobutton(style_frame, text="盘符", variable=self.win_style, value="drive").pack(side="left", padx=(12, 0))

        tree_frame = ttk.Frame(self, padding=(12, 0, 12, 12))
        tree_frame.pack(fill="both", expand=True)

        columns = ("name", "mac_root", "windows_unc_root", "windows_drive_root")
        self.tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=12)
        self.tree.heading("name", text="名称")
        self.tree.heading("mac_root", text="macOS 根")
        self.tree.heading("windows_unc_root", text="Windows UNC/IP 根")
        self.tree.heading("windows_drive_root", text="Windows 盘符根")
        self.tree.column("name", width=150)
        self.tree.column("mac_root", width=250)
        self.tree.column("windows_unc_root", width=270)
        self.tree.column("windows_drive_root", width=160)
        vs = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        hs = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        hs.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        self.tree.bind("<Double-1>", lambda _e: self.edit_mapping())

        button_frame = ttk.Frame(self, padding=(12, 0, 12, 12))
        button_frame.pack(fill="x")

        ttk.Button(button_frame, text="新增", command=self.add_mapping).pack(side="left")
        ttk.Button(button_frame, text="编辑", command=self.edit_mapping).pack(side="left", padx=(8, 0))
        ttk.Button(button_frame, text="删除", command=self.delete_mapping).pack(side="left", padx=(8, 0))
        ttk.Button(button_frame, text="恢复默认", command=self.reset_defaults).pack(side="left", padx=(16, 0))
        ttk.Button(button_frame, text="保存", command=self.save).pack(side="right")

        self.refresh_tree()

    def _close(self) -> None:
        if self._on_close_cb:
            self._on_close_cb()
        self.destroy()

    def refresh_tree(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for mapping in self.config_data.get("root_mappings", []):
            self.tree.insert(
                "",
                "end",
                values=(
                    mapping.get("name", ""),
                    mapping.get("mac_root", ""),
                    mapping.get("windows_unc_root", ""),
                    mapping.get("windows_drive_root", ""),
                ),
            )

    def add_mapping(self) -> None:
        dlg = MappingFormDialog(self, "新增路径映射")
        if dlg.result:
            self.config_data.setdefault("root_mappings", []).append(dlg.result)
            self.refresh_tree()

    def edit_mapping(self) -> None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一条映射。", parent=self)
            return
        index = self.tree.index(selection[0])
        current = self.config_data["root_mappings"][index]
        dlg = MappingFormDialog(self, "编辑路径映射", initial=current)
        if dlg.result:
            self.config_data["root_mappings"][index] = dlg.result
            self.refresh_tree()

    def delete_mapping(self) -> None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一条映射。", parent=self)
            return
        index = self.tree.index(selection[0])
        del self.config_data["root_mappings"][index]
        self.refresh_tree()

    def reset_defaults(self) -> None:
        if not messagebox.askyesno("确认恢复默认", "将覆盖当前编辑中的映射列表为内置默认映射，是否继续？", parent=self):
            return
        self.config_data = default_config()
        self.win_style.set(self.config_data.get("preferred_windows_style", "drive"))
        self.refresh_tree()

    def save(self) -> None:
        self.config_data["preferred_windows_style"] = self.win_style.get()
        saved = save_config(self.config_data)
        self.on_save(saved)
        self._close()


class PRRelinkApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=16)
        self.master.title(f"PRRelink v{__version__}")
        self.master.geometry("1160x840")
        self.master.minsize(980, 680)
        self.master.protocol("WM_DELETE_WINDOW", self._on_close)

        self.config_data = load_config()
        self.file_paths: list[str] = []
        self.path_mode = tk.StringVar(value="none")
        self.platform_target = tk.StringVar(value="none")
        self.version_target = tk.StringVar(value="none")
        self.windows_style = tk.StringVar(value=self.config_data.get("preferred_windows_style", "drive"))
        self.manual_media_target_root = tk.StringVar(value="")
        self.manual_project_target_root = tk.StringVar(value="")
        self.output_dir_var = tk.StringVar(value="")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="就绪")
        self.run_button_text = tk.StringVar(value="执行")
        self.manual_sel_summary_var = tk.StringVar(value="")

        self.manual_candidates: list[RepathCandidate] = []
        self.manual_candidate_previews: list[RepathPreview] = []
        self._manual_user_cleared = False
        self._last_manual_scan_key: tuple | None = None
        self._manual_scan_seq = 0

        self.worker_thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.event_queue: queue.Queue[dict] = queue.Queue()
        self.is_running = False
        self.completed_outputs: list[str] = []
        self.completed_count = 0
        self._settings_win: MappingEditor | None = None
        self._dnd_available = False

        self.pack(fill="both", expand=True)
        self._build_ui()
        self.after(100, self._poll_events)
        self.log(f"已加载配置。当前映射数: {len(build_mappings(self.config_data))}")
        self.after(150, self._setup_native_mac_drop)

    def _build_ui(self) -> None:
        top = ttk.LabelFrame(self, text="工程文件", padding=12)
        top.pack(fill="x", expand=False)

        list_frame = ttk.Frame(top)
        list_frame.pack(fill="both", expand=True)

        self.file_list = tk.Listbox(list_frame, height=4, selectmode=tk.EXTENDED)
        vscroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.file_list.yview)
        hscroll = ttk.Scrollbar(list_frame, orient="horizontal", command=self.file_list.xview)
        self.file_list.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)
        self.file_list.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, sticky="ew")
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)

        file_buttons = ttk.Frame(top, padding=(0, 8, 0, 0))
        file_buttons.pack(fill="x")
        self.pick_files_btn = ttk.Button(file_buttons, text="选择工程", command=self.pick_files_replace)
        self.pick_files_btn.pack(side="left")
        self.remove_files_btn = ttk.Button(file_buttons, text="移除选中", command=self.remove_selected_files)
        self.remove_files_btn.pack(side="left", padx=(8, 0))
        self.clear_files_btn = ttk.Button(file_buttons, text="清空列表", command=self.clear_files)
        self.clear_files_btn.pack(side="left", padx=(8, 0))
        self.settings_btn = ttk.Button(file_buttons, text="设置", command=self.open_settings)
        self.settings_btn.pack(side="left", padx=(8, 0))
        ttk.Label(
            top,
            text="可直接将 .prproj 工程拖放到窗口或工程列表中。",
            foreground="#666",
        ).pack(anchor="w", pady=(6, 0))

        ops = ttk.LabelFrame(self, text="执行选项", padding=12)
        ops.pack(fill="x", pady=(10, 0))

        path_mode_row = ttk.Frame(ops)
        path_mode_row.pack(fill="x")
        ttk.Label(path_mode_row, text="路径切换").pack(side="left")
        path_mode_values = [PATH_MODE_OPTIONS[key] for key in PATH_MODE_OPTIONS]
        self.path_mode_combo = ttk.Combobox(path_mode_row, state="readonly", values=path_mode_values, width=16)
        self.path_mode_combo.pack(side="left", padx=(10, 0))
        self.path_mode_combo.current(0)
        self.path_mode_combo.bind("<<ComboboxSelected>>", self.on_path_mode_changed)

        ttk.Label(path_mode_row, text="预设切换").pack(side="left", padx=(18, 0))
        platform_values = [PLATFORM_OPTIONS[key] for key in PLATFORM_OPTIONS]
        self.platform_combo = ttk.Combobox(path_mode_row, state="readonly", values=platform_values, width=18)
        self.platform_combo.pack(side="left", padx=(10, 0))
        self.platform_combo.current(0)
        self.platform_combo.bind("<<ComboboxSelected>>", self.on_platform_changed)
        self.platform_target.set("windows")

        ttk.Label(path_mode_row, text="Windows 输出风格").pack(side="left", padx=(20, 0))
        self.windows_style_unc = ttk.Radiobutton(path_mode_row, text="UNC / IP", variable=self.windows_style, value="unc")
        self.windows_style_unc.pack(side="left", padx=(10, 0))
        self.windows_style_drive = ttk.Radiobutton(path_mode_row, text="盘符", variable=self.windows_style, value="drive")
        self.windows_style_drive.pack(side="left", padx=(10, 0))

        manual_media_row = ttk.Frame(ops)
        manual_media_row.pack(fill="x", pady=(8, 0))
        ttk.Label(manual_media_row, text="新素材路径", width=10).pack(side="left")
        self.manual_media_entry = ttk.Entry(manual_media_row, textvariable=self.manual_media_target_root, width=62)
        self.manual_media_entry.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.manual_media_entry.bind("<Return>", self.on_manual_target_entry_changed)
        self.manual_media_entry.bind("<FocusOut>", self.on_manual_target_entry_changed)
        self.manual_media_pick_button = ttk.Button(manual_media_row, text="选择文件夹", command=self.pick_manual_media_dir)
        self.manual_media_pick_button.pack(side="left", padx=(8, 0))

        manual_project_row = ttk.Frame(ops)
        manual_project_row.pack(fill="x", pady=(8, 0))
        ttk.Label(manual_project_row, text="新工程路径", width=10).pack(side="left")
        self.manual_project_entry = ttk.Entry(manual_project_row, textvariable=self.manual_project_target_root, width=62)
        self.manual_project_entry.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.manual_project_entry.bind("<Return>", self.on_manual_target_entry_changed)
        self.manual_project_entry.bind("<FocusOut>", self.on_manual_target_entry_changed)
        self.manual_project_pick_button = ttk.Button(manual_project_row, text="选择文件夹", command=self.pick_manual_project_dir)
        self.manual_project_pick_button.pack(side="left", padx=(8, 0))

        version_row = ttk.Frame(ops)
        version_row.pack(fill="x", pady=(8, 0))
        ttk.Label(version_row, text="修改版本", width=10).pack(side="left")
        self.version_values = ["不降级"] + list(get_supported_downgrade_targets())
        self.version_combo = ttk.Combobox(version_row, state="readonly", values=self.version_values, width=16)
        self.version_combo.pack(side="left", padx=(8, 0))
        self.version_combo.current(0)
        self.version_combo.bind("<<ComboboxSelected>>", self.on_version_changed)

        ttk.Label(version_row, text="输出目录（留空则输出到原工程同目录）").pack(side="left", padx=(18, 0))
        self.output_dir_entry = ttk.Entry(version_row, textvariable=self.output_dir_var)
        self.output_dir_entry.pack(side="left", padx=(8, 0), fill="x", expand=True)
        self.output_dir_pick_button = ttk.Button(version_row, text="选择…", command=self.pick_output_dir)
        self.output_dir_pick_button.pack(side="left", padx=(6, 0))

        compare_frame = ttk.LabelFrame(self, text="路径对照（手动模式）", padding=10)
        compare_frame.pack(fill="x", pady=(10, 0))

        manual_candidate_row = ttk.Frame(compare_frame)
        manual_candidate_row.pack(fill="x")
        candidate_list_frame = ttk.Frame(manual_candidate_row)
        candidate_list_frame.pack(side="left", fill="x", expand=True)
        candidate_columns = ("source_root", "target_root", "count", "status")
        self.manual_candidate_tree = ttk.Treeview(
            candidate_list_frame,
            columns=candidate_columns,
            show="headings",
            height=7,
            selectmode="extended",
        )
        self.manual_candidate_tree.heading("source_root", text="修改前路径")
        self.manual_candidate_tree.heading("target_root", text="修改后路径")
        self.manual_candidate_tree.heading("count", text="数量")
        self.manual_candidate_tree.heading("status", text="状态")
        self.manual_candidate_tree.column("source_root", width=360, anchor="w")
        self.manual_candidate_tree.column("target_root", width=360, anchor="w")
        self.manual_candidate_tree.column("count", width=65, anchor="center")
        self.manual_candidate_tree.column("status", width=85, anchor="center")

        cand_vs = ttk.Scrollbar(candidate_list_frame, orient="vertical", command=self.manual_candidate_tree.yview)
        cand_hs = ttk.Scrollbar(candidate_list_frame, orient="horizontal", command=self.manual_candidate_tree.xview)
        self.manual_candidate_tree.configure(yscrollcommand=cand_vs.set, xscrollcommand=cand_hs.set)
        self.manual_candidate_tree.grid(row=0, column=0, sticky="nsew")
        cand_vs.grid(row=0, column=1, sticky="ns")
        cand_hs.grid(row=1, column=0, sticky="ew")
        candidate_list_frame.rowconfigure(0, weight=1)
        candidate_list_frame.columnconfigure(0, weight=1)
        self.manual_candidate_tree.bind("<<TreeviewSelect>>", self.on_manual_candidate_changed)

        manual_candidate_buttons = ttk.Frame(manual_candidate_row)
        manual_candidate_buttons.pack(side="left", padx=(8, 0), anchor="n")
        self.manual_select_all_button = ttk.Button(
            manual_candidate_buttons, text="全选可改写", command=self.select_all_manual_candidates
        )
        self.manual_select_all_button.pack(fill="x")
        self.manual_clear_selection_button = ttk.Button(
            manual_candidate_buttons, text="清空选择", command=self.clear_manual_candidates_selection
        )
        self.manual_clear_selection_button.pack(fill="x", pady=(6, 0))
        self.manual_refresh_button = ttk.Button(
            manual_candidate_buttons, text="重新扫描", command=lambda: self.refresh_manual_candidates(force=True)
        )
        self.manual_refresh_button.pack(fill="x", pady=(6, 0))

        ttk.Label(compare_frame, textvariable=self.manual_sel_summary_var, foreground="#555").pack(
            anchor="w", pady=(4, 0)
        )

        action_frame = ttk.Frame(self, padding=(0, 10, 0, 10))
        action_frame.pack(fill="x")
        self.run_button = ttk.Button(action_frame, textvariable=self.run_button_text, command=self.toggle_run_stop)
        self.run_button.pack(side="left")
        self.open_output_btn = ttk.Button(
            action_frame, text="打开输出目录", command=self.open_output_dir, state="disabled"
        )
        self.open_output_btn.pack(side="left", padx=(8, 0))
        ttk.Button(action_frame, text="清空日志", command=self.clear_log).pack(side="left", padx=(8, 0))

        report_frame = ttk.LabelFrame(self, text="日志 / 报告", padding=10)
        report_frame.pack(fill="both", expand=True)
        report_status = ttk.Frame(report_frame)
        report_status.pack(fill="x", pady=(0, 8))
        ttk.Label(report_status, textvariable=self.status_var).pack(anchor="w")
        ttk.Progressbar(report_status, variable=self.progress_var, maximum=100).pack(fill="x", pady=(6, 0))
        self.output = ScrolledText(report_frame, wrap="word", font=("Menlo", 11))
        self.output.pack(fill="both", expand=True)
        self._update_path_mode_ui()

    def log(self, message: str) -> None:
        self.output.insert("end", message.rstrip() + "\n")
        self.output.see("end")

    def clear_log(self) -> None:
        self.output.delete("1.0", "end")

    def _setup_native_mac_drop(self) -> None:
        """在 macOS 上启用纯标准库原生拖放（无需 tkdnd，支持多文件拖入列表与文件夹拖入路径栏）。"""
        if sys.platform != "darwin":
            return
        try:
            from . import drop_target
        except Exception:
            return

        def _make_drop_cb(target_kind: str):
            def _cb(paths: tuple[str, ...]) -> None:
                # 位于 AppKit 临时 tstate，绝不直接触碰 Tk，只入队由主线程消费
                try:
                    self.event_queue.put({"type": "native_drop", "target": target_kind, "paths": paths})
                except Exception:
                    pass
            return _cb

        ok_files = drop_target.enable_drop(self.master, self.file_list, _make_drop_cb("files"))
        drop_target.enable_drop(self.master, self.manual_media_entry, _make_drop_cb("media_dir"))
        drop_target.enable_drop(self.master, self.manual_project_entry, _make_drop_cb("project_dir"))
        if ok_files:
            self._dnd_available = True
            self.log("已启用 macOS 原生拖放：可把 .prproj 拖入工程列表，或把文件夹拖入手动路径栏。")

    def _ingest_dropped_paths(self, raw_paths: tuple[str, ...], target_kind: str = "files") -> None:
        if self.is_running:
            return
        normalized = tuple(
            p for p in (normalize_dropped_path(item) for item in raw_paths) if p
        )
        if not normalized:
            return
        if target_kind in {"media_dir", "project_dir"}:
            if self.path_mode.get() != "manual":
                return
            picked = Path(normalized[0])
            folder = str(picked.parent if picked.is_file() else picked)
            if target_kind == "media_dir":
                self.manual_media_target_root.set(folder)
            else:
                self.manual_project_target_root.set(folder)
            self.refresh_manual_candidates(silent=True)
            return

        prproj_paths = filter_prproj_paths(normalized)
        ignored = [path for path in normalized if path not in prproj_paths]
        if prproj_paths:
            self.set_files(prproj_paths, append=True)
            self.log(f"拖放加入工程: {len(prproj_paths)} 个")
        if ignored:
            self.log(f"已忽略非 .prproj 文件: {len(ignored)} 个")

    def refresh_file_list(self) -> None:
        self.file_list.delete(0, "end")
        for path in self.file_paths:
            self.file_list.insert("end", path)

    def set_files(self, filenames: tuple[str, ...], *, append: bool) -> None:
        if not filenames or self.is_running:
            return
        if not append:
            self.file_paths = []
        existing = set(self.file_paths)
        for name in filenames:
            if name not in existing:
                self.file_paths.append(name)
                existing.add(name)
        self.refresh_file_list()
        self._last_manual_scan_key = None
        self.log(f"当前工程数: {len(self.file_paths)}")
        if self.path_mode.get() == "manual" and (
            self.manual_media_target_root.get().strip() or self.manual_project_target_root.get().strip()
        ):
            self.refresh_manual_candidates(silent=True)

    def pick_files_replace(self) -> None:
        if self.is_running:
            return
        filenames = filedialog.askopenfilenames(
            title="选择 Premiere 工程",
            filetypes=[("Premiere Project", "*.prproj"), ("All Files", "*.*")],
        )
        self.set_files(filenames, append=False)

    def remove_selected_files(self) -> None:
        if self.is_running:
            return
        selected = list(self.file_list.curselection())
        if not selected:
            messagebox.showinfo("提示", "请先在列表中选择工程。", parent=self.master)
            return
        for index in reversed(selected):
            del self.file_paths[index]
        self.refresh_file_list()
        self._last_manual_scan_key = None
        self.log(f"当前工程数: {len(self.file_paths)}")

    def clear_files(self) -> None:
        if self.is_running:
            return
        self.file_paths = []
        self.refresh_file_list()
        self._last_manual_scan_key = None
        self.log("已清空工程列表。")

    def pick_output_dir(self) -> None:
        if self.is_running:
            return
        selected = filedialog.askdirectory(title="选择输出目录（取消则留空输出到原工程同目录）")
        if selected:
            self.output_dir_var.set(selected)

    def open_output_dir(self) -> None:
        out_dir = self.output_dir_var.get().strip()
        if out_dir and Path(out_dir).exists():
            _open_in_file_manager(out_dir)
            return
        if self.completed_outputs:
            _open_in_file_manager(self.completed_outputs[-1])

    def open_settings(self) -> None:
        if self.is_running:
            return
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_set()
            return

        def _clear_ref() -> None:
            self._settings_win = None

        self._settings_win = MappingEditor(
            self.master, self.config_data, self._on_config_saved, on_close=_clear_ref
        )

    def _on_config_saved(self, config_data: dict) -> None:
        self.config_data = config_data
        self.windows_style.set(config_data.get("preferred_windows_style", "drive"))
        self.log(f"配置已保存。当前映射数: {len(build_mappings(self.config_data))}")
        self._update_path_mode_ui()

    def _set_controls_running_state(self, running: bool) -> None:
        base_state = "disabled" if running else "normal"
        readonly_state = "disabled" if running else "readonly"
        for btn in (
            self.pick_files_btn,
            self.remove_files_btn,
            self.clear_files_btn,
            self.settings_btn,
            self.output_dir_entry,
            self.output_dir_pick_button,
        ):
            btn.configure(state=base_state)
        self.path_mode_combo.configure(state=readonly_state)
        self.version_combo.configure(state=readonly_state)
        if running:
            self.platform_combo.configure(state="disabled")
            self.manual_media_entry.configure(state="disabled")
            self.manual_project_entry.configure(state="disabled")
            self.manual_media_pick_button.configure(state="disabled")
            self.manual_project_pick_button.configure(state="disabled")
            self.manual_candidate_tree.state(["disabled"])
            self.manual_select_all_button.configure(state="disabled")
            self.manual_clear_selection_button.configure(state="disabled")
            self.manual_refresh_button.configure(state="disabled")
            self.windows_style_unc.configure(state="disabled")
            self.windows_style_drive.configure(state="disabled")
        else:
            self._update_path_mode_ui()

    def _update_path_mode_ui(self) -> None:
        if self.is_running:
            return
        mode = self.path_mode.get()
        preset_state = "readonly" if mode == "preset" else "disabled"
        manual_state = "normal" if mode == "manual" else "disabled"
        style_state = "normal" if mode == "preset" and self.platform_target.get() == "windows" else "disabled"

        self.platform_combo.configure(state=preset_state)
        self.manual_media_entry.configure(state=manual_state)
        self.manual_project_entry.configure(state=manual_state)
        self.manual_media_pick_button.configure(state=manual_state)
        self.manual_project_pick_button.configure(state=manual_state)
        self.manual_candidate_tree.state(["!disabled"] if mode == "manual" else ["disabled"])
        self.manual_select_all_button.configure(state=manual_state)
        self.manual_clear_selection_button.configure(state=manual_state)
        self.manual_refresh_button.configure(state=manual_state)
        self.windows_style_unc.configure(state=style_state)
        self.windows_style_drive.configure(state=style_state)

    def on_path_mode_changed(self, _event=None) -> None:
        selected = self.path_mode_combo.get()
        for key, label in PATH_MODE_OPTIONS.items():
            if selected == label:
                self.path_mode.set(key)
                break
        self._update_path_mode_ui()
        if self.path_mode.get() == "manual" and self.file_paths and (
            self.manual_media_target_root.get().strip() or self.manual_project_target_root.get().strip()
        ):
            self.refresh_manual_candidates(silent=True)

    def on_platform_changed(self, _event=None) -> None:
        selected = self.platform_combo.get()
        for key, label in PLATFORM_OPTIONS.items():
            if selected == label:
                self.platform_target.set(key)
                break
        self._update_path_mode_ui()

    def on_version_changed(self, _event=None) -> None:
        selected = self.version_combo.get()
        if selected == "不降级":
            self.version_target.set("none")
            return
        self.version_target.set(selected)

    def _update_manual_selection_summary(self) -> None:
        selected = self.get_selected_manual_candidates()
        total = len(self.manual_candidates)
        if not total:
            self.manual_sel_summary_var.set("")
            return
        self.manual_sel_summary_var.set(f"已选 {len(selected)}/{total} 条候选路径")

    def on_manual_candidate_changed(self, _event=None) -> None:
        selected = self.get_selected_manual_candidates()
        self._manual_user_cleared = bool(self.manual_candidates) and not selected
        self._update_manual_selection_summary()

    def get_selected_manual_candidates(self) -> list[RepathCandidate]:
        result: list[RepathCandidate] = []
        for item_id in self.manual_candidate_tree.selection():
            try:
                index = int(item_id)
            except ValueError:
                continue
            if 0 <= index < len(self.manual_candidates):
                result.append(self.manual_candidates[index])
        return result

    def select_all_manual_candidates(self) -> None:
        if not self.manual_candidates:
            return
        selectable_ids = [
            str(index)
            for index, preview in enumerate(self.manual_candidate_previews)
            if preview.safe_to_apply
        ]
        if not selectable_ids:
            selectable_ids = list(self.manual_candidate_tree.get_children())
        self.manual_candidate_tree.selection_set(*selectable_ids)
        self._manual_user_cleared = False
        self._update_manual_selection_summary()

    def clear_manual_candidates_selection(self) -> None:
        self.manual_candidate_tree.selection_remove(*self.manual_candidate_tree.selection())
        self._manual_user_cleared = True
        self._update_manual_selection_summary()

    def pick_manual_media_dir(self) -> None:
        selected = filedialog.askdirectory(title="选择新素材文件夹")
        if not selected:
            return
        self.manual_media_target_root.set(selected)
        self.refresh_manual_candidates()

    def pick_manual_project_dir(self) -> None:
        selected = filedialog.askdirectory(title="选择新工程文件夹")
        if not selected:
            return
        self.manual_project_target_root.set(selected)
        self.refresh_manual_candidates()

    def on_manual_target_entry_changed(self, _event=None) -> None:
        if self.path_mode.get() != "manual" or self.is_running:
            return
        if self.manual_media_target_root.get().strip() or self.manual_project_target_root.get().strip():
            self.refresh_manual_candidates(silent=True)

    def _apply_manual_candidates_result(
        self,
        candidates: list[RepathCandidate],
        previews: list[RepathPreview],
        media_target_root: str,
        project_target_root: str,
    ) -> None:
        # 关键修复：先基于旧 self.manual_candidates 提取之前选中的根，再覆盖 self.manual_candidates！
        previous_roots = {candidate.root for candidate in self.get_selected_manual_candidates()}
        had_candidates_before = bool(self.manual_candidates)

        self.manual_candidates = candidates
        self.manual_candidate_previews = previews

        for item in self.manual_candidate_tree.get_children():
            self.manual_candidate_tree.delete(item)
        for index, preview in enumerate(previews):
            self.manual_candidate_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    preview.source_root,
                    preview.target_root,
                    preview.count,
                    preview.status,
                ),
            )

        if previous_roots:
            matched_ids = [
                str(index)
                for index, candidate in enumerate(candidates)
                if candidate.root in previous_roots
            ]
            if matched_ids:
                self.manual_candidate_tree.selection_set(*matched_ids)
                self._manual_user_cleared = False
        elif not (had_candidates_before and self._manual_user_cleared) and previews:
            selectable_ids = [
                str(index) for index, preview in enumerate(previews) if preview.safe_to_apply
            ]
            if selectable_ids:
                self.manual_candidate_tree.selection_set(*selectable_ids)

        self._update_manual_selection_summary()

        self.log("")
        self.log("=== 手动切换候选 ===")
        self.log(f"新素材路径: {media_target_root or '(未填写)'}")
        self.log(f"新工程路径: {project_target_root or '(未填写)'}")
        if not candidates:
            self.log("未找到与当前目标项目匹配的 01_Data / 02_剪辑目录 候选。")
            return
        for preview in previews:
            self.log(
                f"  [{preview.count}] {preview.source_root} -> {preview.target_root} [{preview.status}]"
            )
        self.log("仅显示含 01_Data 或 02_剪辑目录 的候选，默认仅选中会实际改写的行。")

    def refresh_manual_candidates(
        self,
        *,
        silent: bool = False,
        force: bool = False,
        sync: bool = False,
    ) -> list[RepathCandidate]:
        media_target_root = self.manual_media_target_root.get().strip()
        project_target_root = self.manual_project_target_root.get().strip()
        if not media_target_root and not project_target_root:
            if not silent:
                messagebox.showwarning("提示", "请先填写或选择新素材路径或新工程路径。", parent=self.master)
            return []

        files = self.get_selected_files()
        if not files:
            if not silent:
                messagebox.showwarning("提示", "请先选择至少一个 .prproj 文件。", parent=self.master)
            return []
        missing_files = [p for p in files if not p.exists()]
        if missing_files:
            if not silent:
                messagebox.showerror("错误", f"文件不存在:\n{missing_files[0]}", parent=self.master)
            return []

        scan_key = (tuple(str(p) for p in files), media_target_root, project_target_root)
        if not force and scan_key == self._last_manual_scan_key:
            return self.manual_candidates
        self._last_manual_scan_key = scan_key

        if sync:
            try:
                candidates = discover_repath_candidates(
                    files,
                    media_target_root or None,
                    project_target_root or None,
                )
            except Exception as exc:  # noqa: BLE001
                if not silent:
                    messagebox.showerror("分析失败", str(exc), parent=self.master)
                self.log(f"[分析失败] {exc}")
                return []
            previews = preview_manual_repath_candidates(
                candidates,
                media_target_root or None,
                project_target_root or None,
            )
            self._apply_manual_candidates_result(candidates, previews, media_target_root, project_target_root)
            return candidates

        # 异步扫描，避免 <FocusOut> 在主线程同步解压大工程造成界面卡顿
        self._manual_scan_seq += 1
        seq = self._manual_scan_seq
        self.status_var.set("正在分析手动切换候选…")

        def _scan_bg() -> None:
            try:
                candidates = discover_repath_candidates(
                    files,
                    media_target_root or None,
                    project_target_root or None,
                )
                previews = preview_manual_repath_candidates(
                    candidates,
                    media_target_root or None,
                    project_target_root or None,
                )
                self.event_queue.put(
                    {
                        "type": "manual_candidates",
                        "seq": seq,
                        "candidates": candidates,
                        "previews": previews,
                        "media_target_root": media_target_root,
                        "project_target_root": project_target_root,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                self.event_queue.put(
                    {
                        "type": "manual_candidates_error",
                        "seq": seq,
                        "silent": silent,
                        "message": str(exc),
                        "trace": traceback.format_exc(),
                    }
                )

        threading.Thread(target=_scan_bg, daemon=True).start()
        return self.manual_candidates

    def get_selected_files(self) -> list[Path]:
        if not self.file_paths:
            return []
        return [Path(item) for item in self.file_paths]

    def toggle_run_stop(self) -> None:
        if self.is_running:
            self.stop_execution()
        else:
            self.start_execution()

    def start_execution(self) -> None:
        files = self.get_selected_files()
        if not files:
            messagebox.showwarning("提示", "请先选择至少一个 .prproj 文件。", parent=self.master)
            return
        for path in files:
            if not path.exists():
                messagebox.showerror("错误", f"文件不存在:\n{path}", parent=self.master)
                return

        path_mode = self.path_mode.get()
        platform_target = self.platform_target.get()
        version_target = self.version_target.get()
        manual_media_target_root = self.manual_media_target_root.get().strip()
        manual_project_target_root = self.manual_project_target_root.get().strip()
        output_dir = self.output_dir_var.get().strip() or None
        windows_style = self.windows_style.get()

        if path_mode == "none" and version_target == "none":
            messagebox.showwarning("提示", "请至少选择一个执行项：路径切换或修改版本。", parent=self.master)
            return
        if path_mode == "preset" and platform_target == "none":
            messagebox.showwarning("提示", "请先选择预设切换目标平台。", parent=self.master)
            return

        manual_candidates: list[RepathCandidate] = []
        if path_mode == "manual":
            if not manual_media_target_root and not manual_project_target_root:
                messagebox.showwarning("提示", "请先填写或选择新素材路径或新工程路径。", parent=self.master)
                return
            scan_key = (tuple(str(p) for p in files), manual_media_target_root, manual_project_target_root)
            if scan_key != self._last_manual_scan_key:
                self.refresh_manual_candidates(silent=True, sync=True)
            manual_candidates = self.get_selected_manual_candidates()
            if not manual_candidates:
                messagebox.showwarning(
                    "提示",
                    "当前未选中任何可改写的 01_Data 或 02_剪辑目录 候选，请先勾选候选行。",
                    parent=self.master,
                )
                return

        config_snapshot = copy.deepcopy(self.config_data)

        self.stop_event.clear()
        self.completed_outputs = []
        self.completed_count = 0
        self.progress_var.set(0)
        self.status_var.set("准备执行…")
        self.is_running = True
        self.run_button_text.set("停止")
        self.open_output_btn.configure(state="disabled")
        self._set_controls_running_state(True)

        self.log("")
        self.log("=== 开始执行 ===")
        self.log(f"工程数: {len(files)}")
        self.log(f"路径切换模式: {path_mode}")
        if path_mode == "preset":
            self.log(f"预设切换: {platform_target} (Windows 风格: {windows_style})")
        elif path_mode == "manual":
            self.log(f"旧项目根数量: {len(manual_candidates)}")
            for candidate in manual_candidates:
                self.log(f"  旧项目根: {candidate.root}")
            self.log(f"新素材路径: {manual_media_target_root or '(未填写)'}")
            self.log(f"新工程路径: {manual_project_target_root or '(未填写)'}")
        self.log(f"修改版本: {version_target}")
        if output_dir:
            self.log(f"输出目录: {output_dir}")

        self.worker_thread = threading.Thread(
            target=self._worker,
            args=(
                files,
                path_mode,
                platform_target,
                version_target,
                windows_style,
                config_snapshot,
                [candidate.root for candidate in manual_candidates] if manual_candidates else None,
                manual_media_target_root or None,
                manual_project_target_root or None,
                output_dir,
            ),
            daemon=True,
        )
        self.worker_thread.start()

    def stop_execution(self) -> None:
        if not self.is_running:
            return
        self.stop_event.set()
        self.status_var.set("正在停止，当前步骤结束后退出…")
        self.log("已请求停止。")

    def _on_close(self) -> None:
        if self.is_running:
            if not messagebox.askyesno("确认退出", "当前有工程正在处理，确定中止并退出吗？", parent=self.master):
                return
            self.stop_event.set()
            if self.worker_thread is not None and self.worker_thread.is_alive():
                self.worker_thread.join(timeout=1.5)
        self.master.destroy()

    def _poll_events(self) -> None:
        try:
            for _ in range(200):
                item = self.event_queue.get_nowait()
                self.handle_event(item)
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self._poll_events)

    def handle_event(self, item: dict) -> None:
        event_type = item["type"]
        if event_type == "log":
            self.log(item["message"])
            return
        if event_type == "native_drop":
            self._ingest_dropped_paths(
                tuple(item.get("paths", ())),
                target_kind=str(item.get("target", "files")),
            )
            return
        if event_type == "progress":
            self.progress_var.set(item["percent"])
            self.status_var.set(item["status"])
            return
        if event_type == "manual_candidates":
            if item["seq"] != self._manual_scan_seq:
                return
            if not self.is_running:
                self.status_var.set("就绪")
            self._apply_manual_candidates_result(
                item["candidates"],
                item["previews"],
                item["media_target_root"],
                item["project_target_root"],
            )
            return
        if event_type == "manual_candidates_error":
            if item["seq"] != self._manual_scan_seq:
                return
            if not self.is_running:
                self.status_var.set("分析失败")
            self.log(f"[分析失败] {item['message']}")
            if not item.get("silent"):
                messagebox.showerror("分析失败", item["message"], parent=self.master)
            return
        if event_type == "file_done":
            self.completed_count += 1
            self.completed_outputs.append(item["output"])
            self.log(item["message"])
            for detail_line in item.get("details", []):
                self.log(detail_line)
            return
        if event_type == "file_error":
            self.log(item["message"])
            return
        if event_type == "done":
            self.is_running = False
            self.run_button_text.set("执行")
            self._set_controls_running_state(False)
            if self.completed_outputs:
                self.open_output_btn.configure(state="normal")
            self.progress_var.set(100 if item["completed"] or item["failed"] else 0)
            self.status_var.set(item["status"])
            summary = f"完成 {item['completed']}/{item['total']} 个工程"
            if item["failed"]:
                summary += f"，失败 {item['failed']} 个"
            if item["warning_files"]:
                summary += f"（其中 {item['warning_files']} 个工程有警告，请查看日志）"
            summary += "。"
            self.log(summary)
            if item["failed"] or item["warning_files"]:
                messagebox.showwarning("执行完成（有警告/失败）", summary, parent=self.master)
            else:
                messagebox.showinfo("执行完成", summary, parent=self.master)
            return
        if event_type == "stopped":
            self.is_running = False
            self.run_button_text.set("执行")
            self._set_controls_running_state(False)
            if self.completed_outputs:
                self.open_output_btn.configure(state="normal")
            self.status_var.set(item["status"])
            self.log(item["message"])
            messagebox.showinfo("已停止", item["message"], parent=self.master)
            return
        if event_type == "error":
            self.is_running = False
            self.run_button_text.set("执行")
            self._set_controls_running_state(False)
            self.status_var.set("执行失败")
            self.log(item.get("trace", item["message"]))
            messagebox.showerror("执行失败", item["message"], parent=self.master)
            return

    def _emit_progress(
        self,
        *,
        file_index: int,
        file_total: int,
        step_index: int,
        steps_per_file: int,
        stage: str,
        processed: int,
        total: int,
        file_path: Path,
    ) -> None:
        total_units = max(file_total * steps_per_file, 1)
        base_units = (file_index - 1) * steps_per_file + step_index
        fraction = 0.0 if total <= 0 else min(1.0, processed / total)
        percent = ((base_units + fraction) / total_units) * 100.0
        pct_step = int(fraction * 100)
        status = f"正在处理 {file_index}/{file_total}: {file_path.name} | {stage} ({pct_step}%)"
        self.event_queue.put(
            {
                "type": "progress",
                "percent": percent,
                "status": status,
            }
        )

    def _worker(
        self,
        files: list[Path],
        path_mode: str,
        platform_target: str,
        version_target: str,
        windows_style: str,
        config_snapshot: dict,
        manual_source_roots: list[str] | None,
        manual_media_target_root: str | None,
        manual_project_target_root: str | None,
        output_dir: str | None,
    ) -> None:
        completed = 0
        failed = 0
        warning_files = 0
        try:
            steps_per_file = int(path_mode != "none") + int(version_target != "none")

            for file_index, source_path in enumerate(files, start=1):
                if self.stop_event.is_set():
                    raise OperationCancelled("任务已停止。")

                self.event_queue.put(
                    {
                        "type": "log",
                        "message": f"[{file_index}/{len(files)}] 开始处理: {source_path}",
                    }
                )

                try:
                    out_path, reports = process_project(
                        source_path,
                        path_mode=path_mode,
                        platform_target=platform_target,
                        version_target=version_target,
                        config=config_snapshot,
                        windows_style=windows_style,
                        manual_source_roots=manual_source_roots,
                        manual_media_target_root=manual_media_target_root,
                        manual_project_target_root=manual_project_target_root,
                        output_dir=output_dir,
                        progress_callback=lambda sp, info, idx=file_index, fp=source_path: self._emit_progress(
                            file_index=idx,
                            file_total=len(files),
                            step_index=sp,
                            steps_per_file=steps_per_file,
                            stage=info["stage"],
                            processed=info["processed"],
                            total=info["total"],
                            file_path=fp,
                        ),
                        should_cancel=self.stop_event.is_set,
                    )
                    has_warn = any(rep.warnings for rep in reports)
                    if has_warn:
                        warning_files += 1
                    completed += 1
                    self.event_queue.put(
                        {
                            "type": "file_done",
                            "output": str(out_path),
                            "message": f"[{file_index}/{len(files)}] 完成: {source_path.name} -> {out_path}",
                            "details": format_report_lines(reports),
                        }
                    )
                except OperationCancelled:
                    raise
                except Exception as exc:  # noqa: BLE001
                    failed += 1
                    self.event_queue.put(
                        {
                            "type": "file_error",
                            "message": (
                                f"[{file_index}/{len(files)}] 失败: {source_path.name} - {exc}\n"
                                f"{traceback.format_exc()}"
                            ),
                        }
                    )

            self.event_queue.put(
                {
                    "type": "done",
                    "completed": completed,
                    "failed": failed,
                    "warning_files": warning_files,
                    "total": len(files),
                    "status": f"已完成 {completed}/{len(files)} 个工程" + (f"（失败 {failed}）" if failed else ""),
                }
            )
        except OperationCancelled:
            self.event_queue.put(
                {
                    "type": "stopped",
                    "status": "任务已停止",
                    "message": f"已停止。已完成 {completed} 个工程，失败 {failed} 个。",
                }
            )
        except Exception as exc:  # noqa: BLE001
            self.event_queue.put(
                {
                    "type": "error",
                    "message": str(exc),
                    "trace": traceback.format_exc(),
                }
            )


def main() -> None:
    if sys.platform == "darwin" and getattr(tk, "TkVersion", 0) < 8.6:
        print(
            f"当前 Python 使用的 Tk 版本过旧（Tk {getattr(tk, 'TkVersion', '?')}），"
            "请改用 PRRelink.command 或带 Tk >= 8.6 的 Python 运行。",
            file=sys.stderr,
        )
        sys.exit(1)

    root = tk.Tk()
    app = PRRelinkApp(root)
    root.mainloop()
