from __future__ import annotations

import gzip
import html
import os
import re
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

from .defaults import DOWNGRADE_RULES


TEXT_NODE_RE = re.compile(r">([^<>]+)<", re.DOTALL)
PROJECT_OPEN_TAG_RE = re.compile(r"<Project\b[^>]*>", re.IGNORECASE)
PROJECT_OBJECT_ID_RE = re.compile(r"""\bObjectID=(["'])1\1""", re.IGNORECASE)
PROJECT_VERSION_ATTR_RE = re.compile(r"""(\bVersion=)(["'])(\d+)(\2)""", re.IGNORECASE)
TAG_RE_TEMPLATE = r"<{tag}\b[^>]*>.*?</{tag}>"

MAC_ROOT_RE = re.compile(r"^/Volumes/([^/]+)")
MAC_POSIX_PATH_RE = re.compile(
    r"^/(?:Volumes|Users|Shared|Applications|private|tmp|var|opt|mnt)/.+",
)
UNC_ROOT_RE = re.compile(r"^\\\\([^\\]+)\\([^\\]+)")
DRIVE_ROOT_RE = re.compile(r"^([A-Za-z]:)(?:[\\/]|$)")
SUPPORTED_MANUAL_FOLDER_NAMES = ("01_Data", "02_剪辑目录")
GZIP_MAGIC = b"\x1f\x8b"


class OperationCancelled(RuntimeError):
    pass


@dataclass
class RootMapping:
    name: str
    mac_root: str
    windows_unc_root: str = ""
    windows_drive_root: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "RootMapping":
        return cls(
            name=str(data.get("name", "")).strip(),
            mac_root=normalize_mac_root(str(data.get("mac_root", "")).strip()),
            windows_unc_root=normalize_windows_root(
                str(data.get("windows_unc_root", "")).strip()
            ),
            windows_drive_root=normalize_windows_root(
                str(data.get("windows_drive_root", "")).strip()
            ),
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "mac_root": self.mac_root,
            "windows_unc_root": self.windows_unc_root,
            "windows_drive_root": self.windows_drive_root,
        }

    def windows_root(self, style: str) -> str:
        if style == "drive" and self.windows_drive_root:
            return self.windows_drive_root
        if style == "unc" and self.windows_unc_root:
            return self.windows_unc_root
        return self.windows_unc_root or self.windows_drive_root

    def all_roots(self) -> list[str]:
        return [root for root in [self.mac_root, self.windows_unc_root, self.windows_drive_root] if root]


@dataclass
class ProjectAnalysis:
    project_path: str
    file_size: int
    gzip_valid: bool
    xml_valid: bool
    project_schema_version: str | None
    container_version: str | None
    detected_roots: dict[str, int]
    unmatched_roots: dict[str, int]
    sample_paths: list[str]


@dataclass
class OperationReport:
    source_path: str
    output_path: str
    operation: str
    changed_paths: int
    unchanged_paths: int
    path_mode: str = "none"
    selected_source_root: str | None = None
    selected_source_roots: list[str] = field(default_factory=list)
    selected_target_root: str | None = None
    rewritten_roots: dict[str, int] = field(default_factory=dict)
    unmatched_roots: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    project_version_before: str | None = None
    project_version_after: str | None = None


@dataclass
class RepathCandidate:
    root: str
    count: int
    path_style: str


@dataclass
class RepathPreview:
    source_root: str
    target_root: str
    count: int
    path_style: str
    status: str
    safe_to_apply: bool


def get_supported_downgrade_targets() -> list[str]:
    return list(DOWNGRADE_RULES.keys())


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _strip_win_extended_prefix(value: str) -> str:
    """剥离 Windows 扩展长路径前缀 \\\\?\\UNC\\ 与 \\\\?\\。"""
    s = value.strip()
    if s.startswith("\\\\?\\UNC\\") or s.startswith("\\\\?\\unc\\"):
        return "\\\\" + s[8:]
    if s.startswith("\\\\?\\") and len(s) > 4:
        return s[4:]
    return s


def normalize_mac_root(root: str) -> str:
    root = _nfc(root.strip())
    if not root:
        return ""
    root = root.replace("\\", "/")
    root = re.sub(r"/+", "/", root)
    if root.endswith("/") and root != "/":
        root = root[:-1]
    return root


def normalize_windows_root(root: str) -> str:
    root = _nfc(root.strip()).replace("/", "\\")
    if not root:
        return ""
    root = _strip_win_extended_prefix(root)
    if root.startswith("\\\\"):
        root = "\\\\" + re.sub(r"\\+", r"\\", root[2:])
    else:
        root = re.sub(r"\\+", r"\\", root)
    if re.match(r"^[A-Za-z]:$", root):
        root += "\\"
    if root.endswith("\\") and not re.match(r"^[A-Za-z]:\\$", root):
        root = root[:-1]
    return root


def is_mac_path(value: str) -> bool:
    s = value.strip()
    return bool(MAC_POSIX_PATH_RE.match(s))


def is_unc_path(value: str) -> bool:
    s = _strip_win_extended_prefix(value)
    return s.startswith("\\\\")


def is_drive_path(value: str) -> bool:
    s = _strip_win_extended_prefix(value)
    return bool(re.match(r"^[A-Za-z]:(?:[\\/]|$)", s))


def is_path_like(value: str) -> bool:
    stripped = value.strip()
    if not stripped:
        return False
    return is_mac_path(stripped) or is_unc_path(stripped) or is_drive_path(stripped)


def path_style(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        return "unknown"
    if is_mac_path(stripped):
        return "mac"
    # 剥离 \\?\ 后先检查盘符再检查 UNC，防止 \\?\T:\... 被误判为 unc
    unprefixed = _strip_win_extended_prefix(stripped)
    if re.match(r"^[A-Za-z]:(?:[\\/]|$)", unprefixed):
        return "drive"
    if unprefixed.startswith("\\\\"):
        return "unc"
    return "unknown"


def detect_root(path_value: str) -> str:
    value = _strip_win_extended_prefix(path_value)
    mac_match = MAC_ROOT_RE.match(value)
    if mac_match:
        return f"/Volumes/{mac_match.group(1)}"
    if is_mac_path(value):
        parts = [p for p in normalize_mac_root(value).split("/") if p]
        if len(parts) >= 2:
            return f"/{parts[0]}/{parts[1]}"
        return f"/{parts[0]}" if parts else value
    unc_match = UNC_ROOT_RE.match(value)
    if unc_match:
        return f"\\\\{unc_match.group(1)}\\{unc_match.group(2)}"
    drive_match = DRIVE_ROOT_RE.match(value)
    if drive_match:
        return f"{drive_match.group(1)}\\"
    return value


def normalize_path(value: str) -> str:
    style = path_style(value)
    if style == "mac":
        return normalize_mac_root(value)
    if style in {"unc", "drive"}:
        return normalize_windows_root(value)
    return value.strip()


def _paths_equal(a: str, b: str) -> bool:
    style_a = path_style(a)
    style_b = path_style(b)
    if style_a != style_b:
        return False
    na = normalize_path(a)
    nb = normalize_path(b)
    if style_a in {"unc", "drive"}:
        return na.casefold() == nb.casefold()
    return na == nb


def get_path_leaf_name(value: str) -> str:
    normalized = normalize_path(value)
    style = path_style(normalized)
    if style == "mac":
        parts = [part for part in normalized.split("/") if part]
        return parts[-1] if parts else ""
    if style in {"unc", "drive"}:
        parts = [part for part in normalized.replace("\\", "/").split("/") if part]
        return parts[-1] if parts else ""
    parts = [part for part in re.split(r"[\\/]+", value.strip()) if part]
    return parts[-1] if parts else ""


def get_path_parent_name(value: str) -> str:
    normalized = normalize_path(value)
    style = path_style(normalized)
    if style == "mac":
        parts = [part for part in normalized.split("/") if part]
        return parts[-2] if len(parts) >= 2 else ""
    if style in {"unc", "drive"}:
        parts = [part for part in normalized.replace("\\", "/").split("/") if part]
        return parts[-2] if len(parts) >= 2 else ""
    parts = [part for part in re.split(r"[\\/]+", value.strip()) if part]
    return parts[-2] if len(parts) >= 2 else ""


def _split_path_components(value: str) -> tuple[str, str, list[str]]:
    normalized = normalize_path(value)
    style = path_style(normalized)
    if style == "mac":
        parts = [part for part in normalized.split("/") if part]
        return style, "/", parts
    if style == "unc":
        body = normalized[2:]
        parts = [part for part in body.split("\\") if part]
        if len(parts) < 2:
            return style, normalized, []
        return style, f"\\\\{parts[0]}\\{parts[1]}", parts[2:]
    if style == "drive":
        base = normalized[:3] if len(normalized) >= 3 else normalized
        remainder = normalized[len(base):].lstrip("\\")
        parts = [part for part in remainder.split("\\") if part]
        return style, base, parts
    return style, normalized, []


def _join_path_components(style: str, base: str, parts: list[str]) -> str:
    if style == "mac":
        if not parts:
            return "/"
        return "/" + "/".join(parts)
    if style == "unc":
        if not parts:
            return normalize_windows_root(base)
        return normalize_windows_root(base) + "\\" + "\\".join(parts)
    if style == "drive":
        root = normalize_windows_root(base)
        if not parts:
            return root
        separator = "" if root.endswith("\\") else "\\"
        return root + separator + "\\".join(parts)
    return base


def _extract_relative_parts(path_value: str, root_value: str) -> list[str] | None:
    normalized_root = normalize_path(root_value)
    normalized_value = normalize_path(path_value)
    root_style = path_style(normalized_root)
    value_style = path_style(normalized_value)
    if root_style == "unknown" or value_style != root_style:
        return None

    if root_style == "mac":
        if normalized_value == normalized_root:
            return []
        boundary = normalized_root + "/"
        if not normalized_value.startswith(boundary):
            return None
        suffix = normalized_value[len(normalized_root):].lstrip("/")
        return [part for part in suffix.split("/") if part]

    # Windows (unc / drive) 根路径不区分大小写，但保留后缀原始大小写
    boundary = normalized_root if normalized_root.endswith("\\") else normalized_root + "\\"
    val_cf = normalized_value.casefold()
    root_cf = normalized_root.casefold()
    boundary_cf = boundary.casefold()
    if val_cf == root_cf:
        return []
    if not val_cf.startswith(boundary_cf):
        return None
    suffix = normalized_value[len(normalized_root):].lstrip("\\")
    return [part for part in suffix.split("\\") if part]


def _build_target_path(target_root: str, relative_parts: list[str]) -> str:
    normalized_target = normalize_path(target_root)
    style = path_style(normalized_target)
    if style == "mac":
        if not relative_parts:
            return normalized_target
        return normalized_target + "/" + "/".join(relative_parts)
    if style in {"unc", "drive"}:
        if not relative_parts:
            return normalized_target
        separator = "" if normalized_target.endswith("\\") else "\\"
        return normalized_target + separator + "\\".join(relative_parts)
    raise ValueError(f"Unsupported target root: {target_root}")


def _contains_supported_manual_folder(parts: list[str]) -> bool:
    supported = {name.casefold() for name in SUPPORTED_MANUAL_FOLDER_NAMES}
    return any(part.casefold() in supported for part in parts)


def _folder_type_from_path(path_value: str) -> str | None:
    leaf = get_path_leaf_name(path_value)
    for folder_name in SUPPORTED_MANUAL_FOLDER_NAMES:
        if leaf.casefold() == folder_name.casefold():
            return folder_name
    return None


def discover_repath_candidates(
    source_path: str | Path | list[str | Path],
    media_target_root: str | Path | None = None,
    project_target_root: str | Path | None = None,
) -> list[RepathCandidate]:
    """扫描一个或多个 .prproj，发现与目标项目匹配的 01_Data / 02_剪辑目录 旧根候选。"""
    target_project_names: set[str] = set()
    for target_root in (media_target_root, project_target_root):
        if not target_root:
            continue
        parent_name = get_path_parent_name(str(target_root))
        if parent_name:
            target_project_names.add(parent_name.casefold())
    if not target_project_names:
        return []

    if isinstance(source_path, (str, Path)):
        paths = [source_path]
    else:
        paths = list(source_path)

    supported_cf = {name.casefold() for name in SUPPORTED_MANUAL_FOLDER_NAMES}
    counter: Counter[str] = Counter()
    styles: dict[str, str] = {}

    for single_path in paths:
        xml_text = read_prproj_xml(single_path)
        for value in extract_paths(xml_text):
            style, base, parts = _split_path_components(value)
            if style == "unknown" or not parts:
                continue
            for index, part in enumerate(parts):
                if part.casefold() not in target_project_names:
                    continue
                relative_parts = parts[index + 1 :]
                if not _contains_supported_manual_folder(relative_parts):
                    continue
                supported_index = next(
                    (
                        relative_index
                        for relative_index, relative_part in enumerate(relative_parts, start=index + 1)
                        if relative_part.casefold() in supported_cf
                    ),
                    None,
                )
                if supported_index is None:
                    continue
                candidate = _join_path_components(style, base, parts[: supported_index + 1])
                normalized_candidate = normalize_path(candidate)
                counter[normalized_candidate] += 1
                styles[normalized_candidate] = style
                # 每条路径只计入一次，避免同名嵌套目录（如 Demo/Demo/01_Data）重复计数
                break

    return [
        RepathCandidate(root=root, count=count, path_style=styles[root])
        for root, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def preview_manual_repath_candidates(
    candidates: list[RepathCandidate],
    media_target_root: str | None,
    project_target_root: str | None,
    config: dict | None = None,
) -> list[RepathPreview]:
    del config  # 保留参数签名兼容旧调用方
    normalized_media_target_root = normalize_path(media_target_root) if media_target_root else ""
    normalized_project_target_root = normalize_path(project_target_root) if project_target_root else ""
    previews: list[RepathPreview] = []

    for candidate in candidates:
        folder_type = _folder_type_from_path(candidate.root)
        if folder_type == "01_Data":
            resolved_target = normalized_media_target_root or candidate.root
            has_target = bool(normalized_media_target_root)
        elif folder_type == "02_剪辑目录":
            resolved_target = normalized_project_target_root or candidate.root
            has_target = bool(normalized_project_target_root)
        else:
            resolved_target = candidate.root
            has_target = False

        actually_changes = has_target and not _paths_equal(candidate.root, resolved_target)
        previews.append(
            RepathPreview(
                source_root=candidate.root,
                target_root=resolved_target,
                count=candidate.count,
                path_style=candidate.path_style,
                status="将修改" if actually_changes else "保持不变",
                safe_to_apply=actually_changes,
            )
        )
    return previews


def read_prproj_xml_with_meta(path: str | Path) -> tuple[str, bool]:
    """读取 .prproj（自动兼容 gzip 压缩与未压缩纯 XML 及 UTF-8 BOM），返回 (xml_text, is_gzip)。"""
    raw_bytes = Path(path).read_bytes()
    if raw_bytes.startswith(GZIP_MAGIC):
        xml_bytes = gzip.decompress(raw_bytes)
        is_gzip = True
    else:
        xml_bytes = raw_bytes
        is_gzip = False
    return xml_bytes.decode("utf-8-sig"), is_gzip


def read_prproj_xml(path: str | Path) -> str:
    xml_text, _ = read_prproj_xml_with_meta(path)
    return xml_text


def write_prproj_xml(
    xml_text: str,
    output_path: str | Path,
    *,
    compressed: bool = True,
    compresslevel: int = 6,
) -> None:
    """原子写出 .prproj（默认 gzip level 6，兼顾速度与体积，避免中途写坏目标文件）。"""
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".prrelink_", suffix=".tmp", dir=str(dst.parent))
    try:
        if compressed:
            with os.fdopen(fd, "wb") as raw_fh:
                with gzip.GzipFile(filename="", mode="wb", compresslevel=compresslevel, fileobj=raw_fh) as gz:
                    gz.write(xml_text.encode("utf-8"))
        else:
            with os.fdopen(fd, "wb") as raw_fh:
                raw_fh.write(xml_text.encode("utf-8"))
        os.replace(tmp_name, dst)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def extract_paths(xml_text: str) -> list[str]:
    paths: list[str] = []
    for match in TEXT_NODE_RE.finditer(xml_text):
        text = match.group(1)
        if text != text.strip():
            continue
        value = html.unescape(text)
        if is_path_like(value):
            paths.append(value)
    return paths


def get_container_version(xml_text: str) -> str | None:
    match = re.search(r"""<PremiereData\b[^>]*\bVersion=(["'])(\d+)\1""", xml_text)
    return match.group(2) if match else None


def _find_main_project_tag(xml_text: str) -> re.Match[str] | None:
    for match in PROJECT_OPEN_TAG_RE.finditer(xml_text):
        tag_text = match.group(0)
        if PROJECT_OBJECT_ID_RE.search(tag_text) and PROJECT_VERSION_ATTR_RE.search(tag_text):
            return match
    return None


def get_project_schema_version(xml_text: str) -> str | None:
    match = _find_main_project_tag(xml_text)
    if not match:
        return None
    ver_match = PROJECT_VERSION_ATTR_RE.search(match.group(0))
    return ver_match.group(3) if ver_match else None


def _replace_main_project_version(xml_text: str, new_version: str) -> tuple[str, int]:
    match = _find_main_project_tag(xml_text)
    if not match:
        return xml_text, 0
    old_tag = match.group(0)
    new_tag, count = PROJECT_VERSION_ATTR_RE.subn(
        rf"\g<1>\g<2>{new_version}\g<4>",
        old_tag,
        count=1,
    )
    if not count:
        return xml_text, 0
    updated = xml_text[: match.start()] + new_tag + xml_text[match.end() :]
    return updated, 1


def _root_lookup_key(root: str) -> str:
    norm = normalize_path(root)
    if path_style(norm) in {"unc", "drive"}:
        return norm.casefold()
    return norm


def analyze_project(path: str | Path, config: dict) -> ProjectAnalysis:
    xml_text, is_gzip = read_prproj_xml_with_meta(path)
    paths = extract_paths(xml_text)
    roots = Counter(detect_root(item) for item in paths)
    configured_keys = {
        _root_lookup_key(root)
        for mapping in build_mappings(config)
        for root in mapping.all_roots()
    }
    unmatched = {
        root: count
        for root, count in roots.items()
        if _root_lookup_key(root) not in configured_keys
    }
    return ProjectAnalysis(
        project_path=str(path),
        file_size=Path(path).stat().st_size,
        gzip_valid=is_gzip,
        xml_valid=xml_text.lstrip().startswith("<?xml"),
        project_schema_version=get_project_schema_version(xml_text),
        container_version=get_container_version(xml_text),
        detected_roots=dict(sorted(roots.items())),
        unmatched_roots=dict(sorted(unmatched.items())),
        sample_paths=paths[:20],
    )


def build_mappings(config: dict) -> list[RootMapping]:
    return [RootMapping.from_dict(item) for item in config.get("root_mappings", [])]


def replace_text_nodes(
    xml_text: str,
    replace_value: Callable[[str], tuple[str, str | None, str | None]],
    *,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    stage_name: str = "",
) -> tuple[str, int, int, Counter, Counter]:
    """单遍扫描替换文本节点，避免全量双遍正则扫描，按字节进度回报。"""
    changed = 0
    unchanged = 0
    rewritten: Counter[str] = Counter()
    unmatched: Counter[str] = Counter()
    xml_len = max(len(xml_text), 1)
    processed_paths = 0

    if progress_callback:
        progress_callback(
            {
                "stage": stage_name,
                "processed": 0,
                "total": xml_len,
            }
        )

    def _sub(match: re.Match[str]) -> str:
        nonlocal changed, unchanged, processed_paths
        original_text = match.group(1)
        if original_text != original_text.strip():
            return match.group(0)

        value = html.unescape(original_text)
        if not is_path_like(value):
            return match.group(0)

        if should_cancel and should_cancel():
            raise OperationCancelled("Operation stopped by user.")

        new_value, rewritten_root, unmatched_root = replace_value(value)
        processed_paths += 1
        if progress_callback and processed_paths % 250 == 0:
            progress_callback(
                {
                    "stage": stage_name,
                    "processed": match.end(),
                    "total": xml_len,
                }
            )

        if new_value == value:
            unchanged += 1
            if unmatched_root:
                unmatched[unmatched_root] += 1
            return match.group(0)

        changed += 1
        if rewritten_root:
            rewritten[rewritten_root] += 1
        escaped = escape(new_value, {'"': "&quot;"})
        return f">{escaped}<"

    updated = TEXT_NODE_RE.sub(_sub, xml_text)
    if progress_callback:
        progress_callback(
            {
                "stage": stage_name,
                "processed": xml_len,
                "total": xml_len,
            }
        )
    return updated, changed, unchanged, rewritten, unmatched


def _prepare_mac_to_win_rules(
    mappings: list[RootMapping],
    style: str,
) -> list[tuple[str, str]]:
    """按 mac_root 长度降序预构建映射，防止短前缀遮蔽长前缀。"""
    rules: list[tuple[str, str]] = []
    for mapping in mappings:
        if not mapping.mac_root:
            continue
        rules.append((mapping.mac_root, mapping.windows_root(style)))
    rules.sort(key=lambda item: len(item[0]), reverse=True)
    return rules


def _prepare_win_to_mac_rules(
    mappings: list[RootMapping],
) -> list[tuple[str, str, str, str]]:
    """
    预构建 Windows->Mac 规则：(normalized_win_root, root_cf, boundary_cf, mac_root)，
    跳过 mac_root 为空的映射，并按前缀长度降序排列。
    """
    rules: list[tuple[str, str, str, str]] = []
    for mapping in mappings:
        if not mapping.mac_root:
            continue
        for win_root in (mapping.windows_unc_root, mapping.windows_drive_root):
            if not win_root:
                continue
            norm_root = normalize_windows_root(win_root)
            boundary = norm_root if norm_root.endswith("\\") else norm_root + "\\"
            rules.append((norm_root, norm_root.casefold(), boundary.casefold(), mapping.mac_root))
    rules.sort(key=lambda item: len(item[0]), reverse=True)
    return rules


def convert_path_to_windows(
    path_value: str,
    mappings: list[RootMapping],
    style: str,
    *,
    _rules: list[tuple[str, str]] | None = None,
) -> tuple[str, str | None, str | None]:
    if is_unc_path(path_value) or is_drive_path(path_value):
        return path_value, None, None

    normalized_value = normalize_mac_root(path_value)
    rules = _rules if _rules is not None else _prepare_mac_to_win_rules(mappings, style)
    for prefix, target_root in rules:
        if normalized_value == prefix or normalized_value.startswith(prefix + "/"):
            if not target_root:
                return path_value, None, prefix
            suffix = normalized_value[len(prefix):].lstrip("/")
            if suffix:
                windows_suffix = suffix.replace("/", "\\")
                separator = "" if target_root.endswith("\\") else "\\"
                return f"{target_root}{separator}{windows_suffix}", f"{prefix} -> {target_root}", None
            return target_root, f"{prefix} -> {target_root}", None
    return path_value, None, detect_root(path_value) if is_mac_path(path_value) else None


def convert_path_to_mac(
    path_value: str,
    mappings: list[RootMapping],
    *,
    _rules: list[tuple[str, str, str, str]] | None = None,
) -> tuple[str, str | None, str | None]:
    if is_mac_path(path_value):
        return path_value, None, None

    normalized_value = normalize_windows_root(path_value)
    val_cf = normalized_value.casefold()
    rules = _rules if _rules is not None else _prepare_win_to_mac_rules(mappings)
    for norm_root, root_cf, boundary_cf, mac_root in rules:
        if val_cf == root_cf or val_cf.startswith(boundary_cf):
            suffix = normalized_value[len(norm_root):].lstrip("\\")
            if suffix:
                mac_suffix = suffix.replace("\\", "/")
                return f"{mac_root}/{mac_suffix}", f"{norm_root} -> {mac_root}", None
            return mac_root, f"{norm_root} -> {mac_root}", None
    return path_value, None, detect_root(path_value) if is_unc_path(path_value) or is_drive_path(path_value) else None


def build_output_path(
    source_path: str | Path,
    suffix: str,
    output_dir: str | Path | None = None,
) -> Path:
    source = Path(source_path)
    if source.suffix.lower() == ".prproj":
        out_name = f"{source.stem}_{suffix}{source.suffix}"
    else:
        out_name = f"{source.name}_{suffix}"
    if output_dir:
        return Path(output_dir) / out_name
    return source.with_name(out_name)


def _apply_preset_relink_xml(
    xml_text: str,
    source_path: str | Path,
    output_path: str | Path,
    target_platform: str,
    config: dict,
    windows_style: str | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[str, OperationReport]:
    mappings = build_mappings(config)
    style = windows_style or config.get("preferred_windows_style", "unc")

    if target_platform == "windows":
        win_rules = _prepare_mac_to_win_rules(mappings, style)
        transform = lambda value: convert_path_to_windows(value, mappings, style, _rules=win_rules)
    elif target_platform == "mac":
        mac_rules = _prepare_win_to_mac_rules(mappings)
        transform = lambda value: convert_path_to_mac(value, mappings, _rules=mac_rules)
    else:
        raise ValueError(f"Unsupported target platform: {target_platform}")

    updated_xml, changed, unchanged, rewritten, unmatched = replace_text_nodes(
        xml_text,
        transform,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
        stage_name=f"relink:{target_platform}",
    )
    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    warnings: list[str] = []
    if not changed:
        warnings.append("未改写任何路径（可能路径已为目标平台或未匹配到已配置映射）。")
    if unmatched:
        warnings.append(f"存在 {len(unmatched)} 个未配置的根目录路径，已保持原样。")

    report = OperationReport(
        source_path=str(source_path),
        output_path=str(output_path),
        operation=f"relink:{target_platform}",
        changed_paths=changed,
        unchanged_paths=unchanged,
        path_mode="preset",
        rewritten_roots=dict(rewritten),
        unmatched_roots=dict(unmatched),
        warnings=warnings,
        project_version_before=get_project_schema_version(xml_text),
        project_version_after=get_project_schema_version(updated_xml),
    )
    return updated_xml, report


def _apply_manual_repath_xml(
    xml_text: str,
    source_path: str | Path,
    output_path: str | Path,
    source_root: str | list[str],
    media_target_root: str | None = None,
    project_target_root: str | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[str, OperationReport]:
    source_roots = [source_root] if isinstance(source_root, str) else list(source_root)
    normalized_source_roots = [normalize_path(root) for root in source_roots if str(root).strip()]
    normalized_media_target_root = normalize_path(media_target_root) if media_target_root else ""
    normalized_project_target_root = normalize_path(project_target_root) if project_target_root else ""
    if not normalized_source_roots:
        raise ValueError("At least one source root must be selected.")
    for root in normalized_source_roots:
        if path_style(root) == "unknown":
            raise ValueError(f"Unsupported source root: {root}")
    if not normalized_media_target_root and not normalized_project_target_root:
        raise ValueError("At least one target root must be provided.")
    if normalized_media_target_root and path_style(normalized_media_target_root) == "unknown":
        raise ValueError(f"Unsupported media target root: {media_target_root}")
    if normalized_project_target_root and path_style(normalized_project_target_root) == "unknown":
        raise ValueError(f"Unsupported project target root: {project_target_root}")

    # 预先按长度降序配好 (source_root, target_root) 对，避免内层循环重复计算
    source_target_pairs: list[tuple[str, str]] = []
    for sr in sorted(normalized_source_roots, key=len, reverse=True):
        folder_type = _folder_type_from_path(sr)
        if folder_type == "01_Data":
            tr = normalized_media_target_root
        elif folder_type == "02_剪辑目录":
            tr = normalized_project_target_root
        else:
            tr = ""
        source_target_pairs.append((sr, tr))

    def transform(value: str) -> tuple[str, str | None, str | None]:
        for sr, tr in source_target_pairs:
            relative_parts = _extract_relative_parts(value, sr)
            if relative_parts is None:
                continue
            if not tr:
                return value, None, None
            rebuilt = _build_target_path(tr, relative_parts)
            if _paths_equal(rebuilt, value):
                return value, None, None
            return rebuilt, f"{sr} -> {tr}", None
        return value, None, None

    updated_xml, changed, unchanged, rewritten, unmatched = replace_text_nodes(
        xml_text,
        transform,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
        stage_name="relink:manual",
    )
    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    warnings: list[str] = []
    if not changed:
        warnings.append("没有 01_Data 或 02_剪辑目录 路径与所选旧根匹配并发生变更。")

    report = OperationReport(
        source_path=str(source_path),
        output_path=str(output_path),
        operation="relink:manual",
        changed_paths=changed,
        unchanged_paths=unchanged,
        path_mode="manual",
        selected_source_root=normalized_source_roots[0] if len(normalized_source_roots) == 1 else None,
        selected_source_roots=normalized_source_roots,
        selected_target_root=normalized_project_target_root or normalized_media_target_root or None,
        rewritten_roots=dict(rewritten),
        unmatched_roots=dict(unmatched),
        warnings=warnings,
        project_version_before=get_project_schema_version(xml_text),
        project_version_after=get_project_schema_version(updated_xml),
    )
    return updated_xml, report


def _apply_downgrade_xml(
    xml_text: str,
    source_path: str | Path,
    output_path: str | Path,
    target_version: str,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[str, OperationReport]:
    rule = DOWNGRADE_RULES.get(target_version)
    if not rule:
        raise ValueError(f"Unsupported downgrade target: {target_version}")

    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    version_before = get_project_schema_version(xml_text)
    target_schema = str(rule["project_version"])
    warnings: list[str] = []

    if progress_callback:
        progress_callback({"stage": f"downgrade:{target_version}", "processed": 0, "total": 1})

    if version_before and version_before.isdigit() and int(version_before) <= int(target_schema):
        warnings.append(
            f"原工程 schema 版本（{version_before}）不高于目标 {target_version}（{target_schema}），"
            "仍按指定目标版本写入，请确认是否为预期操作。"
        )

    updated_xml, replacements = _replace_main_project_version(xml_text, target_schema)

    for tag in rule.get("remove_tag_patterns", []):
        updated_xml, removals = re.subn(
            TAG_RE_TEMPLATE.format(tag=re.escape(tag)),
            "",
            updated_xml,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if removals:
            warnings.append(f"Removed {removals} <{tag}> node(s).")

    for replacement in rule.get("text_replacements", []):
        updated_xml, applied = re.subn(
            replacement["pattern"],
            replacement["replacement"],
            updated_xml,
            flags=re.DOTALL,
        )
        if applied:
            warnings.append(f"Applied replacement: {replacement['pattern']}")

    if not replacements:
        warnings.append("未找到主 <Project ObjectID=\"1\" Version=\"...\"> 版本标记，工程版本号未变更。")

    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    if progress_callback:
        progress_callback({"stage": f"downgrade:{target_version}", "processed": 1, "total": 1})

    warnings.append("仅改写版本门槛，并非严格无损降级。")
    warnings.append(
        f"在 {target_version} 中首次打开时若提示需要修复/已损坏，允许修复并重新保存后再人工检查序列。"
    )

    report = OperationReport(
        source_path=str(source_path),
        output_path=str(output_path),
        operation=f"downgrade:{target_version}",
        changed_paths=replacements,
        unchanged_paths=0,
        path_mode="version",
        warnings=warnings,
        project_version_before=version_before,
        project_version_after=get_project_schema_version(updated_xml),
    )
    return updated_xml, report


def relink_project(
    source_path: str | Path,
    target_platform: str,
    config: dict,
    windows_style: str | None = None,
    output_path: str | Path | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> OperationReport:
    xml_text, is_gzip = read_prproj_xml_with_meta(source_path)
    suffix = "Win" if target_platform == "windows" else "Mac"
    final_output = Path(output_path) if output_path else build_output_path(source_path, suffix)
    updated_xml, report = _apply_preset_relink_xml(
        xml_text,
        source_path=source_path,
        output_path=final_output,
        target_platform=target_platform,
        config=config,
        windows_style=windows_style,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
    )
    write_prproj_xml(updated_xml, final_output, compressed=is_gzip)
    return report


def manual_repath_project(
    source_path: str | Path,
    source_root: str | list[str],
    media_target_root: str | None = None,
    project_target_root: str | None = None,
    config: dict | None = None,
    output_path: str | Path | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> OperationReport:
    del config  # 保留参数签名兼容旧调用方
    xml_text, is_gzip = read_prproj_xml_with_meta(source_path)
    final_output = Path(output_path) if output_path else build_output_path(source_path, "ManualRelink")
    updated_xml, report = _apply_manual_repath_xml(
        xml_text,
        source_path=source_path,
        output_path=final_output,
        source_root=source_root,
        media_target_root=media_target_root,
        project_target_root=project_target_root,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
    )
    write_prproj_xml(updated_xml, final_output, compressed=is_gzip)
    return report


def downgrade_project(
    source_path: str | Path,
    target_version: str,
    output_path: str | Path | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> OperationReport:
    xml_text, is_gzip = read_prproj_xml_with_meta(source_path)
    final_output = Path(output_path) if output_path else build_output_path(source_path, target_version)
    updated_xml, report = _apply_downgrade_xml(
        xml_text,
        source_path=source_path,
        output_path=final_output,
        target_version=target_version,
        progress_callback=progress_callback,
        should_cancel=should_cancel,
    )
    write_prproj_xml(updated_xml, final_output, compressed=is_gzip)
    return report


def process_project(
    source_path: str | Path,
    *,
    path_mode: str = "none",
    platform_target: str = "none",
    version_target: str = "none",
    config: dict | None = None,
    windows_style: str | None = None,
    manual_source_roots: list[str] | None = None,
    manual_media_target_root: str | None = None,
    manual_project_target_root: str | None = None,
    output_dir: str | Path | None = None,
    output_path: str | Path | None = None,
    progress_callback: Callable[[int, dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[Path, list[OperationReport]]:
    """
    内存单遍流水线：一次读取 → 串联执行路径切换与版本改写 → 一次原子写出，
    消除串联模式下的中间临时文件和双遍 gzip 压缩开销，并返回每步的完整报告。
    """
    if path_mode == "none" and version_target == "none":
        raise ValueError("No operation was specified.")

    suffix_parts: list[str] = []
    if path_mode == "preset":
        suffix_parts.append("Win" if platform_target == "windows" else "Mac")
    elif path_mode == "manual":
        suffix_parts.append("ManualRelink")
    if version_target != "none":
        suffix_parts.append(version_target)

    final_output = (
        Path(output_path)
        if output_path
        else build_output_path(source_path, "_".join(suffix_parts), output_dir=output_dir)
    )

    xml_text, is_gzip = read_prproj_xml_with_meta(source_path)
    reports: list[OperationReport] = []
    step_index = 0

    if path_mode == "preset":
        cb = (lambda info, sp=step_index: progress_callback(sp, info)) if progress_callback else None
        xml_text, rep = _apply_preset_relink_xml(
            xml_text,
            source_path=source_path,
            output_path=final_output,
            target_platform=platform_target,
            config=config or {},
            windows_style=windows_style,
            progress_callback=cb,
            should_cancel=should_cancel,
        )
        reports.append(rep)
        step_index += 1
    elif path_mode == "manual":
        if not manual_source_roots or (not manual_media_target_root and not manual_project_target_root):
            raise ValueError("Manual relink roots were not prepared.")
        cb = (lambda info, sp=step_index: progress_callback(sp, info)) if progress_callback else None
        xml_text, rep = _apply_manual_repath_xml(
            xml_text,
            source_path=source_path,
            output_path=final_output,
            source_root=manual_source_roots,
            media_target_root=manual_media_target_root,
            project_target_root=manual_project_target_root,
            progress_callback=cb,
            should_cancel=should_cancel,
        )
        reports.append(rep)
        step_index += 1

    if version_target != "none":
        cb = (lambda info, sp=step_index: progress_callback(sp, info)) if progress_callback else None
        xml_text, rep = _apply_downgrade_xml(
            xml_text,
            source_path=source_path,
            output_path=final_output,
            target_version=version_target,
            progress_callback=cb,
            should_cancel=should_cancel,
        )
        reports.append(rep)

    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    write_prproj_xml(xml_text, final_output, compressed=is_gzip)
    return final_output, reports
