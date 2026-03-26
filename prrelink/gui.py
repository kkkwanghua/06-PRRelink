from __future__ import annotations

import json
import os
import queue
import tempfile
import threading
import time
import traceback
from urllib.parse import unquote, urlparse
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

try:
    from tkinterdnd2 import COPY as DND_COPY
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_COPY = None
    DND_FILES = None
    TkinterDnD = None

from .config import load_config, save_config
from .core import (
    OperationCancelled,
    RepathCandidate,
    analyze_project,
    build_mappings,
    build_output_path,
    discover_repath_candidates,
    downgrade_project,
    get_supported_downgrade_targets,
    manual_repath_project,
    preview_manual_repath_candidates,
    relink_project,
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

_DROP_SPLITTER = tk.Tcl()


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


def parse_drop_file_list(raw_data: str) -> tuple[str, ...]:
    if not raw_data.strip():
        return ()
    try:
        items = _DROP_SPLITTER.splitlist(raw_data)
    except tk.TclError:
        items = (raw_data,)
    normalized = []
    for item in items:
        path = normalize_dropped_path(item)
        if path:
            normalized.append(path)
    return tuple(normalized)


def filter_prproj_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(path for path in paths if Path(path).suffix.lower() == ".prproj")


class MappingEditor(tk.Toplevel):
    def __init__(self, master: tk.Misc, config: dict, on_save) -> None:
        super().__init__(master)
        self.title("PRRelink 设置")
        self.geometry("980x420")
        self.resizable(True, True)
        self.config_data = json.loads(json.dumps(config, ensure_ascii=False))
        self.on_save = on_save

        style_frame = ttk.Frame(self, padding=12)
        style_frame.pack(fill="x")

        ttk.Label(style_frame, text="Windows 默认输出风格").pack(side="left")
        self.win_style = tk.StringVar(value=self.config_data.get("preferred_windows_style", "unc"))
        ttk.Radiobutton(style_frame, text="UNC / IP", variable=self.win_style, value="unc").pack(side="left", padx=(12, 0))
        ttk.Radiobutton(style_frame, text="盘符", variable=self.win_style, value="drive").pack(side="left", padx=(12, 0))

        columns = ("name", "mac_root", "windows_unc_root", "windows_drive_root")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=12)
        self.tree.heading("name", text="名称")
        self.tree.heading("mac_root", text="macOS 根")
        self.tree.heading("windows_unc_root", text="Windows UNC/IP 根")
        self.tree.heading("windows_drive_root", text="Windows 盘符根")
        self.tree.column("name", width=140)
        self.tree.column("mac_root", width=250)
        self.tree.column("windows_unc_root", width=260)
        self.tree.column("windows_drive_root", width=180)
        self.tree.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        button_frame = ttk.Frame(self, padding=(12, 0, 12, 12))
        button_frame.pack(fill="x")

        ttk.Button(button_frame, text="新增", command=self.add_mapping).pack(side="left")
        ttk.Button(button_frame, text="编辑", command=self.edit_mapping).pack(side="left", padx=(8, 0))
        ttk.Button(button_frame, text="删除", command=self.delete_mapping).pack(side="left", padx=(8, 0))
        ttk.Button(button_frame, text="保存", command=self.save).pack(side="right")

        self.refresh_tree()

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

    def prompt_mapping(self, initial: dict | None = None) -> dict | None:
        initial = initial or {}
        name = simpledialog.askstring("名称", "映射名称", initialvalue=initial.get("name", ""), parent=self)
        if name is None:
            return None
        mac_root = simpledialog.askstring(
            "macOS 根",
            "例如 /Volumes/养丰人3号工程盘",
            initialvalue=initial.get("mac_root", ""),
            parent=self,
        )
        if mac_root is None:
            return None
        unc_root = simpledialog.askstring(
            "Windows UNC/IP 根",
            r"例如 \\100.16.3.249\养丰人3号工程盘",
            initialvalue=initial.get("windows_unc_root", ""),
            parent=self,
        )
        if unc_root is None:
            return None
        drive_root = simpledialog.askstring(
            "Windows 盘符根",
            "例如 Z:\\",
            initialvalue=initial.get("windows_drive_root", ""),
            parent=self,
        )
        if drive_root is None:
            return None
        return {
            "name": name.strip(),
            "mac_root": mac_root.strip(),
            "windows_unc_root": unc_root.strip(),
            "windows_drive_root": drive_root.strip(),
        }

    def add_mapping(self) -> None:
        mapping = self.prompt_mapping()
        if mapping:
            self.config_data.setdefault("root_mappings", []).append(mapping)
            self.refresh_tree()

    def edit_mapping(self) -> None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一条映射。", parent=self)
            return
        index = self.tree.index(selection[0])
        current = self.config_data["root_mappings"][index]
        updated = self.prompt_mapping(current)
        if updated:
            self.config_data["root_mappings"][index] = updated
            self.refresh_tree()

    def delete_mapping(self) -> None:
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("提示", "请先选择一条映射。", parent=self)
            return
        index = self.tree.index(selection[0])
        del self.config_data["root_mappings"][index]
        self.refresh_tree()

    def save(self) -> None:
        self.config_data["preferred_windows_style"] = self.win_style.get()
        save_config(self.config_data)
        self.on_save(self.config_data)
        self.destroy()


class PRRelinkApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=16)
        self.master.title(f"PRRelink v{__version__}")
        self.master.geometry("1160x820")
        self.master.minsize(1020, 700)

        self.config_data = load_config()
        self.file_paths: list[str] = []
        self.path_mode = tk.StringVar(value="none")
        self.platform_target = tk.StringVar(value="none")
        self.version_target = tk.StringVar(value="none")
        self.windows_style = tk.StringVar(value=self.config_data.get("preferred_windows_style", "unc"))
        self.manual_media_target_root = tk.StringVar(value="")
        self.manual_project_target_root = tk.StringVar(value="")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="就绪")
        self.run_button_text = tk.StringVar(value="执行")
        self.manual_candidates: list[RepathCandidate] = []
        self.manual_candidate_previews = []

        self.worker_thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.event_queue: queue.Queue[dict] = queue.Queue()
        self.is_running = False
        self.completed_outputs: list[str] = []
        self.completed_count = 0
        self._last_drop_signature: tuple[str, float] = ("", 0.0)

        self.pack(fill="both", expand=True)
        self._build_ui()
        self.log("已加载配置。当前映射数: %s" % len(build_mappings(self.config_data)))

    def _build_ui(self) -> None:
        top = ttk.LabelFrame(self, text="工程文件", padding=12)
        top.pack(fill="x", expand=False)

        list_frame = ttk.Frame(top)
        list_frame.pack(fill="both", expand=True)

        self.file_list = tk.Listbox(list_frame, height=4, selectmode=tk.EXTENDED)
        self.file_list.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.file_list.yview)
        scrollbar.pack(side="left", fill="y")
        self.file_list.configure(yscrollcommand=scrollbar.set)
        self._setup_drop_target()

        file_buttons = ttk.Frame(top, padding=(0, 10, 0, 0))
        file_buttons.pack(fill="x")
        ttk.Button(file_buttons, text="选择工程", command=self.pick_files_replace).pack(side="left")
        ttk.Button(file_buttons, text="移除选中", command=self.remove_selected_files).pack(side="left", padx=(8, 0))
        ttk.Button(file_buttons, text="清空列表", command=self.clear_files).pack(side="left", padx=(8, 0))
        ttk.Button(file_buttons, text="设置", command=self.open_settings).pack(side="left", padx=(8, 0))
        ttk.Label(
            top,
            text="可直接将 .prproj 工程拖放到窗口或工程列表中。",
        ).pack(anchor="w", pady=(8, 0))
        ops = ttk.LabelFrame(self, text="执行选项", padding=12)
        ops.pack(fill="x", pady=(12, 0))

        path_mode_row = ttk.Frame(ops)
        path_mode_row.pack(fill="x")
        ttk.Label(path_mode_row, text="路径切换").pack(side="left")
        path_mode_values = [PATH_MODE_OPTIONS[key] for key in PATH_MODE_OPTIONS]
        self.path_mode_combo = ttk.Combobox(path_mode_row, state="readonly", values=path_mode_values, width=20)
        self.path_mode_combo.pack(side="left", padx=(12, 0))
        self.path_mode_combo.current(0)
        self.path_mode_combo.bind("<<ComboboxSelected>>", self.on_path_mode_changed)

        ttk.Label(path_mode_row, text="预设切换").pack(side="left", padx=(20, 0))
        platform_values = [PLATFORM_OPTIONS[key] for key in PLATFORM_OPTIONS]
        self.platform_combo = ttk.Combobox(path_mode_row, state="readonly", values=platform_values, width=20)
        self.platform_combo.pack(side="left", padx=(12, 0))
        self.platform_combo.current(0)
        self.platform_combo.bind("<<ComboboxSelected>>", self.on_platform_changed)
        self.platform_target.set("windows")
        ttk.Label(path_mode_row, text="Windows 输出风格").pack(side="left", padx=(24, 0))
        self.windows_style_unc = ttk.Radiobutton(path_mode_row, text="UNC / IP", variable=self.windows_style, value="unc")
        self.windows_style_unc.pack(side="left", padx=(12, 0))
        self.windows_style_drive = ttk.Radiobutton(path_mode_row, text="盘符", variable=self.windows_style, value="drive")
        self.windows_style_drive.pack(side="left", padx=(12, 0))

        manual_media_row = ttk.Frame(ops)
        manual_media_row.pack(fill="x", pady=(10, 0))
        ttk.Label(manual_media_row, text="新素材路径").pack(side="left")
        self.manual_media_entry = ttk.Entry(manual_media_row, textvariable=self.manual_media_target_root, width=62)
        self.manual_media_entry.pack(side="left", padx=(12, 0), fill="x", expand=True)
        self.manual_media_entry.bind("<Return>", self.on_manual_target_entry_changed)
        self.manual_media_entry.bind("<FocusOut>", self.on_manual_target_entry_changed)
        self.manual_media_pick_button = ttk.Button(manual_media_row, text="选择文件夹", command=self.pick_manual_media_dir)
        self.manual_media_pick_button.pack(side="left", padx=(8, 0))

        manual_project_row = ttk.Frame(ops)
        manual_project_row.pack(fill="x", pady=(10, 0))
        ttk.Label(manual_project_row, text="新工程路径").pack(side="left")
        self.manual_project_entry = ttk.Entry(manual_project_row, textvariable=self.manual_project_target_root, width=62)
        self.manual_project_entry.pack(side="left", padx=(12, 0), fill="x", expand=True)
        self.manual_project_entry.bind("<Return>", self.on_manual_target_entry_changed)
        self.manual_project_entry.bind("<FocusOut>", self.on_manual_target_entry_changed)
        self.manual_project_pick_button = ttk.Button(manual_project_row, text="选择文件夹", command=self.pick_manual_project_dir)
        self.manual_project_pick_button.pack(side="left", padx=(8, 0))

        compare_frame = ttk.LabelFrame(self, text="路径对照", padding=12)
        compare_frame.pack(fill="x", pady=(12, 0))

        manual_candidate_row = ttk.Frame(compare_frame)
        manual_candidate_row.pack(fill="x")
        candidate_list_frame = ttk.Frame(manual_candidate_row)
        candidate_list_frame.pack(side="left", fill="x", expand=True)
        candidate_columns = ("source_root", "target_root", "count", "status")
        self.manual_candidate_tree = ttk.Treeview(
            candidate_list_frame,
            columns=candidate_columns,
            show="headings",
            height=8,
            selectmode="extended",
        )
        self.manual_candidate_tree.heading("source_root", text="修改前路径")
        self.manual_candidate_tree.heading("target_root", text="修改后路径")
        self.manual_candidate_tree.heading("count", text="数量")
        self.manual_candidate_tree.heading("status", text="状态")
        self.manual_candidate_tree.column("source_root", width=360, anchor="w")
        self.manual_candidate_tree.column("target_root", width=360, anchor="w")
        self.manual_candidate_tree.column("count", width=70, anchor="center")
        self.manual_candidate_tree.column("status", width=90, anchor="center")
        self.manual_candidate_tree.pack(side="left", fill="x", expand=True)
        candidate_scroll = ttk.Scrollbar(candidate_list_frame, orient="vertical", command=self.manual_candidate_tree.yview)
        candidate_scroll.pack(side="left", fill="y")
        self.manual_candidate_tree.configure(yscrollcommand=candidate_scroll.set)
        self.manual_candidate_tree.bind("<<TreeviewSelect>>", self.on_manual_candidate_changed)
        manual_candidate_buttons = ttk.Frame(manual_candidate_row)
        manual_candidate_buttons.pack(side="left", padx=(8, 0))
        self.manual_select_all_button = ttk.Button(manual_candidate_buttons, text="全选", command=self.select_all_manual_candidates)
        self.manual_select_all_button.pack(fill="x")
        self.manual_clear_selection_button = ttk.Button(manual_candidate_buttons, text="清空", command=self.clear_manual_candidates_selection)
        self.manual_clear_selection_button.pack(fill="x", pady=(6, 0))

        version_row = ttk.Frame(ops)
        version_row.pack(fill="x", pady=(10, 0))
        ttk.Label(version_row, text="修改版本").pack(side="left")
        self.version_values = ["不降级"] + list(get_supported_downgrade_targets())
        self.version_combo = ttk.Combobox(version_row, state="readonly", values=self.version_values, width=28)
        self.version_combo.pack(side="left", padx=(12, 0))
        self.version_combo.current(0)
        self.version_combo.bind("<<ComboboxSelected>>", self.on_version_changed)

        action_frame = ttk.Frame(self, padding=(0, 12, 0, 12))
        action_frame.pack(fill="x")
        self.run_button = ttk.Button(action_frame, textvariable=self.run_button_text, command=self.toggle_run_stop)
        self.run_button.pack(side="left")
        ttk.Button(action_frame, text="清空日志", command=self.clear_log).pack(side="left", padx=(8, 0))

        report_frame = ttk.LabelFrame(self, text="日志 / 报告", padding=12)
        report_frame.pack(fill="both", expand=True)
        report_status = ttk.Frame(report_frame)
        report_status.pack(fill="x", pady=(0, 10))
        ttk.Label(report_status, textvariable=self.status_var).pack(anchor="w")
        ttk.Progressbar(report_status, variable=self.progress_var, maximum=100).pack(fill="x", pady=(8, 0))
        self.output = ScrolledText(report_frame, wrap="word", font=("Menlo", 12))
        self.output.pack(fill="both", expand=True)
        self._update_path_mode_ui()

    def log(self, message: str) -> None:
        self.output.insert("end", message.rstrip() + "\n")
        self.output.see("end")

    def clear_log(self) -> None:
        self.output.delete("1.0", "end")

    def _setup_drop_target(self) -> None:
        if not DND_FILES or not hasattr(self.master, "drop_target_register"):
            return
        for widget in (self.master, self, self.file_list):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_drop_files)

    def on_drop_files(self, event) -> str | None:
        raw_data = getattr(event, "data", "")
        now = time.monotonic()
        if raw_data == self._last_drop_signature[0] and now - self._last_drop_signature[1] < 0.5:
            return DND_COPY
        self._last_drop_signature = (raw_data, now)
        raw_paths = parse_drop_file_list(raw_data)
        prproj_paths = filter_prproj_paths(raw_paths)
        ignored = [path for path in raw_paths if path not in prproj_paths]
        if prproj_paths:
            self.set_files(prproj_paths, append=True)
            self.log(f"拖放加入工程: {len(prproj_paths)} 个")
        if ignored:
            self.log(f"已忽略非 .prproj 文件: {len(ignored)} 个")
        return DND_COPY

    def refresh_file_list(self) -> None:
        self.file_list.delete(0, "end")
        for path in self.file_paths:
            self.file_list.insert("end", path)

    def set_files(self, filenames: tuple[str, ...], *, append: bool) -> None:
        if not filenames:
            return
        if not append:
            self.file_paths = []
        existing = set(self.file_paths)
        for name in filenames:
            if name not in existing:
                self.file_paths.append(name)
                existing.add(name)
        self.refresh_file_list()
        self.log(f"当前工程数: {len(self.file_paths)}")

    def pick_files_replace(self) -> None:
        filenames = filedialog.askopenfilenames(
            title="选择 Premiere 工程",
            filetypes=[("Premiere Project", "*.prproj"), ("All Files", "*.*")],
        )
        self.set_files(filenames, append=False)

    def pick_files_append(self) -> None:
        filenames = filedialog.askopenfilenames(
            title="追加 Premiere 工程",
            filetypes=[("Premiere Project", "*.prproj"), ("All Files", "*.*")],
        )
        self.set_files(filenames, append=True)

    def remove_selected_files(self) -> None:
        selected = list(self.file_list.curselection())
        if not selected:
            messagebox.showinfo("提示", "请先在列表中选择工程。", parent=self.master)
            return
        for index in reversed(selected):
            del self.file_paths[index]
        self.refresh_file_list()
        self.log(f"当前工程数: {len(self.file_paths)}")

    def clear_files(self) -> None:
        self.file_paths = []
        self.refresh_file_list()
        self.log("已清空工程列表。")

    def open_settings(self) -> None:
        MappingEditor(self.master, self.config_data, self._on_config_saved)

    def _on_config_saved(self, config_data: dict) -> None:
        self.config_data = config_data
        self.windows_style.set(config_data.get("preferred_windows_style", "unc"))
        self.log("配置已保存。")
        self._update_path_mode_ui()

    def _update_path_mode_ui(self) -> None:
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
        self.windows_style_unc.configure(state=style_state)
        self.windows_style_drive.configure(state=style_state)

    def on_path_mode_changed(self, _event=None) -> None:
        selected = self.path_mode_combo.get()
        for key, label in PATH_MODE_OPTIONS.items():
            if selected == label:
                self.path_mode.set(key)
                break
        self._update_path_mode_ui()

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

    def on_manual_candidate_changed(self, _event=None) -> None:
        candidates = self.get_selected_manual_candidates()
        if candidates:
            roots = " | ".join(candidate.root for candidate in candidates)
            self.log(f"已选择路径对照: {roots}")

    def get_selected_manual_candidates(self) -> list[RepathCandidate]:
        indexes = []
        for item_id in self.manual_candidate_tree.selection():
            try:
                indexes.append(int(item_id))
            except ValueError:
                continue
        return [self.manual_candidates[index] for index in indexes]

    def select_all_manual_candidates(self) -> None:
        if not self.manual_candidates:
            return
        self.manual_candidate_tree.selection_set(*self.manual_candidate_tree.get_children())
        self.on_manual_candidate_changed()

    def clear_manual_candidates_selection(self) -> None:
        self.manual_candidate_tree.selection_remove(*self.manual_candidate_tree.selection())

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
        if self.path_mode.get() != "manual":
            return
        if self.manual_media_target_root.get().strip() or self.manual_project_target_root.get().strip():
            self.refresh_manual_candidates(silent=True)

    def refresh_manual_candidates(self, *, silent: bool = False) -> list[RepathCandidate]:
        media_target_root = self.manual_media_target_root.get().strip()
        project_target_root = self.manual_project_target_root.get().strip()
        if not media_target_root and not project_target_root:
            if not silent:
                messagebox.showwarning("提示", "请先填写或选择新素材路径或新工程路径。", parent=self.master)
            return []

        path = self.get_analysis_target()
        if not path:
            if not silent:
                messagebox.showwarning("提示", "请先选择至少一个 .prproj 文件。", parent=self.master)
            return []
        if not path.exists():
            if not silent:
                messagebox.showerror("错误", f"文件不存在:\n{path}", parent=self.master)
            return []

        try:
            candidates = discover_repath_candidates(
                path,
                media_target_root or None,
                project_target_root or None,
            )
        except Exception as exc:  # noqa: BLE001
            if not silent:
                messagebox.showerror("分析失败", str(exc), parent=self.master)
            self.log(traceback.format_exc())
            return []

        self.manual_candidates = candidates
        previous_roots = {candidate.root for candidate in self.get_selected_manual_candidates()}
        previews = preview_manual_repath_candidates(
            candidates,
            media_target_root or None,
            project_target_root or None,
            self.config_data,
        )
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
            for index, candidate in enumerate(candidates):
                if candidate.root in previous_roots:
                    self.manual_candidate_tree.selection_add(str(index))
        elif previews:
            selectable_ids = [str(index) for index, preview in enumerate(previews) if preview.safe_to_apply]
            if selectable_ids:
                self.manual_candidate_tree.selection_set(*selectable_ids)

        self.log("")
        self.log("=== 手动切换候选 ===")
        self.log(f"新素材路径: {media_target_root or '(未填写)'}")
        self.log(f"新工程路径: {project_target_root or '(未填写)'}")
        if not candidates:
            self.log("未找到与当前目标项目匹配的 01_Data / 02_剪辑目录 候选。")
            return []
        for preview in previews:
            self.log(
                f"  [{preview.count}] {preview.source_root} -> {preview.target_root} [{preview.status}]"
            )
        if candidates:
            self.log("仅显示含 01_Data 或 02_剪辑目录 的候选，默认只会选中可实际改写的行。")
        return candidates

    def get_selected_files(self) -> list[Path]:
        if not self.file_paths:
            return []
        return [Path(item) for item in self.file_paths]

    def get_analysis_target(self) -> Path | None:
        selection = self.file_list.curselection()
        if selection:
            return Path(self.file_paths[selection[0]])
        files = self.get_selected_files()
        return files[0] if files else None

    def run_analysis(self) -> None:
        path = self.get_analysis_target()
        if not path:
            messagebox.showwarning("提示", "请先选择至少一个 .prproj 文件。", parent=self.master)
            return
        if not path.exists():
            messagebox.showerror("错误", f"文件不存在:\n{path}", parent=self.master)
            return
        try:
            report = analyze_project(path, self.config_data)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("分析失败", str(exc), parent=self.master)
            self.log(traceback.format_exc())
            return

        self.log("")
        self.log("=== 分析结果 ===")
        self.log(f"文件: {report.project_path}")
        self.log(f"大小: {report.file_size} bytes")
        self.log(f"容器版本: {report.container_version}")
        self.log(f"工程 schema 版本: {report.project_schema_version}")
        self.log(f"检测到根路径数量: {len(report.detected_roots)}")
        for root, count in report.detected_roots.items():
            self.log(f"  {count:>6}  {root}")
        if report.unmatched_roots:
            self.log("未配置根路径:")
            for root, count in report.unmatched_roots.items():
                self.log(f"  {count:>6}  {root}")
        if report.sample_paths:
            self.log("路径样本:")
            for item in report.sample_paths[:8]:
                self.log(f"  {item}")
        if self.path_mode.get() == "manual" and (
            self.manual_media_target_root.get().strip() or self.manual_project_target_root.get().strip()
        ):
            self.refresh_manual_candidates(silent=True)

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
        manual_candidates = self.get_selected_manual_candidates()

        if path_mode == "none" and version_target == "none":
            messagebox.showwarning("提示", "请至少选择一个执行项：路径切换或修改版本。", parent=self.master)
            return
        if path_mode == "preset" and platform_target == "none":
            messagebox.showwarning("提示", "请先选择预设切换目标平台。", parent=self.master)
            return
        if path_mode == "manual":
            if not manual_media_target_root and not manual_project_target_root:
                messagebox.showwarning("提示", "请先填写或选择新素材路径或新工程路径。", parent=self.master)
                return
            self.refresh_manual_candidates(silent=True)
            manual_candidates = self.get_selected_manual_candidates()
            if not manual_candidates:
                messagebox.showwarning("提示", "请先分析并至少选择一条可改写的 01_Data 或 02_剪辑目录 候选。", parent=self.master)
                return

        self.stop_event.clear()
        self.completed_outputs = []
        self.completed_count = 0
        self.progress_var.set(0)
        self.status_var.set("准备执行...")
        self.is_running = True
        self.run_button_text.set("停止")
        self.log("")
        self.log("=== 开始执行 ===")
        self.log(f"工程数: {len(files)}")
        self.log(f"路径切换模式: {path_mode}")
        if path_mode == "preset":
            self.log(f"预设切换: {platform_target}")
        elif path_mode == "manual":
            self.log(f"旧项目根数量: {len(manual_candidates)}")
            for candidate in manual_candidates:
                self.log(f"  旧项目根: {candidate.root}")
            self.log(f"新素材路径: {manual_media_target_root or '(未填写)'}")
            self.log(f"新工程路径: {manual_project_target_root or '(未填写)'}")
        self.log(f"修改版本: {version_target}")

        self.worker_thread = threading.Thread(
            target=self._worker,
            args=(
                files,
                path_mode,
                platform_target,
                version_target,
                self.windows_style.get(),
                [candidate.root for candidate in manual_candidates] if manual_candidates else None,
                manual_media_target_root or None,
                manual_project_target_root or None,
            ),
            daemon=True,
        )
        self.worker_thread.start()
        self.after(100, self.process_queue)

    def stop_execution(self) -> None:
        if not self.is_running:
            return
        self.stop_event.set()
        self.status_var.set("正在停止，当前步骤结束后退出...")
        self.log("已请求停止。")

    def process_queue(self) -> None:
        while True:
            try:
                item = self.event_queue.get_nowait()
            except queue.Empty:
                break
            self.handle_event(item)

        if self.is_running:
            self.after(100, self.process_queue)

    def handle_event(self, item: dict) -> None:
        event_type = item["type"]
        if event_type == "log":
            self.log(item["message"])
            return
        if event_type == "progress":
            self.progress_var.set(item["percent"])
            self.status_var.set(item["status"])
            return
        if event_type == "file_done":
            self.completed_count += 1
            self.completed_outputs.append(item["output"])
            self.log(item["message"])
            return
        if event_type == "done":
            self.is_running = False
            self.run_button_text.set("执行")
            self.progress_var.set(100 if item["completed"] else self.progress_var.get())
            self.status_var.set(item["status"])
            summary = f"完成 {item['completed']}/{item['total']} 个工程。"
            self.log(summary)
            messagebox.showinfo("执行完成", summary, parent=self.master)
            return
        if event_type == "stopped":
            self.is_running = False
            self.run_button_text.set("执行")
            self.status_var.set(item["status"])
            self.log(item["message"])
            messagebox.showinfo("已停止", item["message"], parent=self.master)
            return
        if event_type == "error":
            self.is_running = False
            self.run_button_text.set("执行")
            self.status_var.set("执行失败")
            self.log(item["message"])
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
        fraction = 1.0 if total == 0 else processed / max(total, 1)
        percent = ((base_units + fraction) / total_units) * 100
        status = (
            f"正在处理 {file_index}/{file_total}: {file_path.name} | "
            f"{stage} {processed}/{total}"
        )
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
        manual_source_roots: list[str] | None,
        manual_media_target_root: str | None,
        manual_project_target_root: str | None,
    ) -> None:
        try:
            steps_per_file = int(path_mode != "none") + int(version_target != "none")
            completed = 0

            for file_index, source_path in enumerate(files, start=1):
                if self.stop_event.is_set():
                    raise OperationCancelled("任务已停止。")

                self.event_queue.put(
                    {
                        "type": "log",
                        "message": f"[{file_index}/{len(files)}] 开始处理: {source_path}",
                    }
                )

                original_path = source_path
                current_path = source_path
                temp_paths: list[str] = []
                step_index = 0
                final_report = None

                try:
                    if path_mode == "preset":
                        platform_suffix = "Win" if platform_target == "windows" else "Mac"
                        if version_target != "none":
                            temp_file = tempfile.NamedTemporaryFile(prefix="prrelink_", suffix=".prproj", delete=False)
                            temp_file.close()
                            platform_output = Path(temp_file.name)
                            temp_paths.append(platform_output.as_posix())
                        else:
                            platform_output = build_output_path(original_path, platform_suffix)

                        report = relink_project(
                            current_path,
                            target_platform=platform_target,
                            config=self.config_data,
                            windows_style=windows_style,
                            output_path=platform_output,
                            progress_callback=lambda info, idx=file_index, sp=step_index, fp=original_path: self._emit_progress(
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
                        current_path = Path(report.output_path)
                        final_report = report
                        step_index += 1
                    elif path_mode == "manual":
                        if not manual_source_roots or (not manual_media_target_root and not manual_project_target_root):
                            raise RuntimeError("Manual relink roots were not prepared.")
                        if version_target != "none":
                            temp_file = tempfile.NamedTemporaryFile(prefix="prrelink_", suffix=".prproj", delete=False)
                            temp_file.close()
                            manual_output = Path(temp_file.name)
                            temp_paths.append(manual_output.as_posix())
                        else:
                            manual_output = build_output_path(original_path, "ManualRelink")

                        report = manual_repath_project(
                            current_path,
                            source_root=manual_source_roots,
                            media_target_root=manual_media_target_root,
                            project_target_root=manual_project_target_root,
                            config=self.config_data,
                            output_path=manual_output,
                            progress_callback=lambda info, idx=file_index, sp=step_index, fp=original_path: self._emit_progress(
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
                        current_path = Path(report.output_path)
                        final_report = report
                        step_index += 1

                    if version_target != "none":
                        suffix_parts = []
                        if path_mode == "preset":
                            suffix_parts.append("Win" if platform_target == "windows" else "Mac")
                        elif path_mode == "manual":
                            suffix_parts.append("ManualRelink")
                        suffix_parts.append(version_target)
                        version_output = build_output_path(original_path, "_".join(suffix_parts))
                        report = downgrade_project(
                            current_path,
                            version_target,
                            output_path=version_output,
                            progress_callback=lambda info, idx=file_index, sp=step_index, fp=original_path: self._emit_progress(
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
                        current_path = Path(report.output_path)
                        final_report = report
                        step_index += 1

                    if final_report is None:
                        raise RuntimeError("No operation was executed.")

                    completed += 1
                    self.event_queue.put(
                        {
                            "type": "file_done",
                            "output": final_report.output_path,
                            "message": (
                                f"[{file_index}/{len(files)}] 完成: {original_path.name} -> "
                                f"{final_report.output_path}"
                            ),
                        }
                    )
                finally:
                    for temp_path in temp_paths:
                        try:
                            os.unlink(temp_path)
                        except FileNotFoundError:
                            pass

            self.event_queue.put(
                {
                    "type": "done",
                    "completed": completed,
                    "total": len(files),
                    "status": f"已完成 {completed}/{len(files)} 个工程",
                }
            )
        except OperationCancelled:
            self.event_queue.put(
                {
                    "type": "stopped",
                    "status": "任务已停止",
                    "message": f"已停止。已完成 {completed} 个工程。",
                }
            )
        except Exception as exc:  # noqa: BLE001
            self.event_queue.put(
                {
                    "type": "error",
                    "message": f"{exc}\n\n{traceback.format_exc()}",
                }
            )


def main() -> None:
    if TkinterDnD is not None:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    app = PRRelinkApp(root)
    app.mainloop()
