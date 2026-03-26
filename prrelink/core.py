from __future__ import annotations

import gzip
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape, unescape

from .defaults import DOWNGRADE_RULES


TEXT_NODE_RE = re.compile(r">([^<>]+)<", re.DOTALL)
PROJECT_TAG_RE = re.compile(
    r'(<Project\b[^>]*\bObjectID="1"[^>]*\bVersion=")(\d+)(")',
    re.IGNORECASE,
)
TAG_RE_TEMPLATE = r"<{tag}\b[^>]*>.*?</{tag}>"
MAC_ROOT_RE = re.compile(r"^/Volumes/([^/]+)")
UNC_ROOT_RE = re.compile(r"^\\\\([^\\]+)\\([^\\]+)")
DRIVE_ROOT_RE = re.compile(r"^([A-Za-z]:)(?:[\\/]|$)")
SUPPORTED_MANUAL_FOLDER_NAMES = ("01_Data", "02_剪辑目录")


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


def normalize_mac_root(root: str) -> str:
    root = root.strip()
    if not root:
        return ""
    root = root.replace("\\", "/")
    root = re.sub(r"/+", "/", root)
    if root.endswith("/") and root != "/":
        root = root[:-1]
    return root


def normalize_windows_root(root: str) -> str:
    root = root.strip().replace("/", "\\")
    if not root:
        return ""
    if root.startswith("\\\\?\\UNC\\"):
        root = "\\\\" + root[8:]
    elif root.startswith("\\\\?\\") and len(root) > 4:
        root = root[4:]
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
    return value.startswith("/Volumes/")


def is_unc_path(value: str) -> bool:
    return value.startswith("\\\\")


def is_drive_path(value: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", value))


def is_path_like(value: str) -> bool:
    stripped = value.strip()
    return is_mac_path(stripped) or is_unc_path(stripped) or is_drive_path(stripped)


def path_style(value: str) -> str:
    stripped = value.strip()
    if is_mac_path(stripped):
        return "mac"
    if is_unc_path(stripped):
        return "unc"
    if is_drive_path(stripped):
        return "drive"
    return "unknown"


def detect_root(path_value: str) -> str:
    value = path_value.strip()
    if value.startswith("\\\\?\\UNC\\"):
        value = "\\\\" + value[8:]
    elif value.startswith("\\\\?\\") and len(value) > 4:
        value = value[4:]
    mac_match = MAC_ROOT_RE.match(value)
    if mac_match:
        return f"/Volumes/{mac_match.group(1)}"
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
    root_style = path_style(root_value)
    value_style = path_style(path_value)
    if root_style == "unknown" or value_style != root_style:
        return None

    normalized_root = normalize_path(root_value)
    normalized_value = normalize_path(path_value)
    if root_style == "mac":
        if normalized_value == normalized_root:
            return []
        boundary = normalized_root + "/"
        if not normalized_value.startswith(boundary):
            return None
        suffix = normalized_value[len(normalized_root):].lstrip("/")
        return [part for part in suffix.split("/") if part]

    boundary = normalized_root if normalized_root.endswith("\\") else normalized_root + "\\"
    if normalized_value == normalized_root:
        return []
    if not normalized_value.startswith(boundary):
        return None
    suffix = normalized_value[len(normalized_root):].lstrip("\\")
    return [part for part in suffix.split("\\") if part]


def _build_target_path(target_root: str, relative_parts: list[str]) -> str:
    style = path_style(target_root)
    normalized_target = normalize_path(target_root)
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
    source_path: str | Path,
    media_target_root: str | Path | None = None,
    project_target_root: str | Path | None = None,
) -> list[RepathCandidate]:
    target_project_name = ""
    for target_root in (media_target_root, project_target_root):
        if not target_root:
            continue
        target_project_name = get_path_parent_name(str(target_root))
        if target_project_name:
            break
    if not target_project_name:
        return []

    xml_text = read_prproj_xml(source_path)
    counter: Counter[str] = Counter()
    styles: dict[str, str] = {}
    for value in extract_paths(xml_text):
        style, base, parts = _split_path_components(value)
        if style == "unknown" or not parts:
            continue
        for index, part in enumerate(parts):
            if part.casefold() != target_project_name.casefold():
                continue
            relative_parts = parts[index + 1 :]
            if not _contains_supported_manual_folder(relative_parts):
                continue
            supported_index = next(
                (
                    relative_index
                    for relative_index, relative_part in enumerate(relative_parts, start=index + 1)
                    if relative_part.casefold() in {name.casefold() for name in SUPPORTED_MANUAL_FOLDER_NAMES}
                ),
                None,
            )
            if supported_index is None:
                continue
            candidate = _join_path_components(style, base, parts[: supported_index + 1])
            normalized_candidate = normalize_path(candidate)
            counter[normalized_candidate] += 1
            styles[normalized_candidate] = style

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
    normalized_media_target_root = normalize_path(media_target_root) if media_target_root else ""
    normalized_project_target_root = normalize_path(project_target_root) if project_target_root else ""
    previews: list[RepathPreview] = []

    for candidate in candidates:
        folder_type = _folder_type_from_path(candidate.root)
        if folder_type == "01_Data":
            resolved_target = normalized_media_target_root or candidate.root
        elif folder_type == "02_剪辑目录":
            resolved_target = normalized_project_target_root or candidate.root
        else:
            resolved_target = candidate.root
        safe_to_apply = bool(folder_type == "01_Data" and normalized_media_target_root) or bool(
            folder_type == "02_剪辑目录" and normalized_project_target_root
        )
        previews.append(
            RepathPreview(
                source_root=candidate.root,
                target_root=resolved_target,
                count=candidate.count,
                path_style=candidate.path_style,
                status="将修改" if safe_to_apply else "保持不变",
                safe_to_apply=safe_to_apply,
            )
        )
    return previews


def read_prproj_xml(path: str | Path) -> str:
    with gzip.open(path, "rb") as fh:
        raw = fh.read()
    return raw.decode("utf-8")


def write_prproj_xml(xml_text: str, output_path: str | Path) -> None:
    with gzip.open(output_path, "wb", compresslevel=9) as fh:
        fh.write(xml_text.encode("utf-8"))


def extract_paths(xml_text: str) -> list[str]:
    paths: list[str] = []
    for match in TEXT_NODE_RE.finditer(xml_text):
        text = match.group(1)
        if text != text.strip():
            continue
        value = unescape(text)
        if is_path_like(value):
            paths.append(value)
    return paths


def get_container_version(xml_text: str) -> str | None:
    match = re.search(r'<PremiereData\b[^>]*\bVersion="(\d+)"', xml_text)
    return match.group(1) if match else None


def get_project_schema_version(xml_text: str) -> str | None:
    match = PROJECT_TAG_RE.search(xml_text)
    return match.group(2) if match else None


def analyze_project(path: str | Path, config: dict) -> ProjectAnalysis:
    xml_text = read_prproj_xml(path)
    paths = extract_paths(xml_text)
    roots = Counter(detect_root(item) for item in paths)
    configured_roots = {
        root
        for mapping in build_mappings(config)
        for root in mapping.all_roots()
    }
    unmatched = {root: count for root, count in roots.items() if root not in configured_roots}
    return ProjectAnalysis(
        project_path=str(path),
        file_size=Path(path).stat().st_size,
        gzip_valid=True,
        xml_valid=xml_text.lstrip().startswith("<?xml"),
        project_schema_version=get_project_schema_version(xml_text),
        container_version=get_container_version(xml_text),
        detected_roots=dict(sorted(roots.items())),
        unmatched_roots=dict(sorted(unmatched.items())),
        sample_paths=paths[:20],
    )


def build_mappings(config: dict) -> list[RootMapping]:
    return [RootMapping.from_dict(item) for item in config.get("root_mappings", [])]


def _mapping_root_for_style(mapping: RootMapping, style: str) -> str:
    if style == "mac":
        return mapping.mac_root
    if style == "unc":
        return mapping.windows_unc_root or mapping.windows_drive_root
    if style == "drive":
        return mapping.windows_drive_root or mapping.windows_unc_root
    return ""


def _mapping_name_parts(name: str) -> tuple[str, str]:
    for suffix in ("工程盘", "素材盘", "音乐音效"):
        if name.endswith(suffix):
            return name[: -len(suffix)], suffix
    return "", name


def _find_mapping_by_storage_root(storage_root: str, mappings: list[RootMapping]) -> RootMapping | None:
    normalized_storage_root = normalize_path(storage_root)
    for mapping in mappings:
        for root in mapping.all_roots():
            if normalize_path(root) == normalized_storage_root:
                return mapping
    return None


def _resolve_manual_target_root(
    source_root: str,
    target_root: str,
    mappings: list[RootMapping],
) -> tuple[str | None, str | None]:
    normalized_target_root = normalize_path(target_root)
    target_style = path_style(normalized_target_root)
    target_storage_root = detect_root(normalized_target_root)
    target_relative_parts = _extract_relative_parts(normalized_target_root, target_storage_root)
    if target_relative_parts is None:
        target_relative_parts = []

    normalized_source_root = normalize_path(source_root)
    source_storage_root = detect_root(normalized_source_root)
    if normalize_path(source_storage_root) == normalize_path(target_storage_root):
        return normalized_target_root, None

    source_mapping = _find_mapping_by_storage_root(source_storage_root, mappings)
    target_mapping = _find_mapping_by_storage_root(target_storage_root, mappings)
    if not source_mapping or not target_mapping:
        return None, source_storage_root

    target_family, _target_role = _mapping_name_parts(target_mapping.name)
    _source_family, source_role = _mapping_name_parts(source_mapping.name)
    if not target_family or not source_role:
        return None, source_storage_root

    counterpart_name = f"{target_family}{source_role}"
    counterpart_mapping = next((item for item in mappings if item.name == counterpart_name), None)
    if counterpart_mapping is None:
        return None, source_storage_root

    counterpart_storage_root = _mapping_root_for_style(counterpart_mapping, target_style)
    if not counterpart_storage_root:
        return None, source_storage_root

    return _build_target_path(counterpart_storage_root, target_relative_parts), None


def replace_text_nodes(
    xml_text: str,
    replace_value: Callable[[str], tuple[str, str | None, str | None]],
    *,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    stage_name: str = "",
) -> tuple[str, int, int, Counter, Counter]:
    changed = 0
    unchanged = 0
    rewritten = Counter()
    unmatched = Counter()
    total = len(extract_paths(xml_text))
    processed = 0

    if progress_callback:
        progress_callback(
            {
                "stage": stage_name,
                "processed": 0,
                "total": total,
            }
        )

    def _sub(match: re.Match[str]) -> str:
        nonlocal changed, unchanged, processed
        original_text = match.group(1)
        if original_text != original_text.strip():
            return match.group(0)

        value = unescape(original_text)
        if not is_path_like(value):
            return match.group(0)

        if should_cancel and should_cancel():
            raise OperationCancelled("Operation stopped by user.")

        new_value, rewritten_root, unmatched_root = replace_value(value)
        if new_value == value:
            unchanged += 1
            if unmatched_root:
                unmatched[unmatched_root] += 1
            processed += 1
            if progress_callback and (processed % 250 == 0 or processed == total):
                progress_callback(
                    {
                        "stage": stage_name,
                        "processed": processed,
                        "total": total,
                    }
                )
            return match.group(0)

        changed += 1
        if rewritten_root:
            rewritten[rewritten_root] += 1
        escaped = escape(new_value, {'"': "&quot;"})
        processed += 1
        if progress_callback and (processed % 250 == 0 or processed == total):
            progress_callback(
                {
                    "stage": stage_name,
                    "processed": processed,
                    "total": total,
                }
            )
        return f">{escaped}<"

    updated = TEXT_NODE_RE.sub(_sub, xml_text)
    if progress_callback and total == 0:
        progress_callback(
            {
                "stage": stage_name,
                "processed": 0,
                "total": 0,
            }
        )
    return updated, changed, unchanged, rewritten, unmatched


def convert_path_to_windows(
    path_value: str,
    mappings: list[RootMapping],
    style: str,
) -> tuple[str, str | None, str | None]:
    if is_unc_path(path_value) or is_drive_path(path_value):
        return path_value, None, None

    normalized_value = path_value.replace("\\", "/")
    normalized_value = re.sub(r"/+", "/", normalized_value)
    for mapping in mappings:
        if not mapping.mac_root:
            continue
        prefix = mapping.mac_root
        if normalized_value == prefix or normalized_value.startswith(prefix + "/"):
            target_root = mapping.windows_root(style)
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
) -> tuple[str, str | None, str | None]:
    if is_mac_path(path_value):
        return path_value, None, None

    for mapping in mappings:
        for windows_root in [mapping.windows_unc_root, mapping.windows_drive_root]:
            if not windows_root:
                continue
            normalized_root = normalize_windows_root(windows_root)
            normalized_value = normalize_windows_root(path_value)
            boundary = normalized_root if normalized_root.endswith("\\") else normalized_root + "\\"
            if normalized_value == normalized_root or normalized_value.startswith(boundary):
                suffix = normalized_value[len(normalized_root):].lstrip("\\")
                if suffix:
                    mac_suffix = suffix.replace("\\", "/")
                    return f"{mapping.mac_root}/{mac_suffix}", f"{normalized_root} -> {mapping.mac_root}", None
                return mapping.mac_root, f"{normalized_root} -> {mapping.mac_root}", None
    return path_value, None, detect_root(path_value) if is_unc_path(path_value) or is_drive_path(path_value) else None


def build_output_path(source_path: str | Path, suffix: str) -> Path:
    source = Path(source_path)
    if source.suffix.lower() == ".prproj":
        return source.with_name(f"{source.stem}_{suffix}{source.suffix}")
    return source.with_name(f"{source.name}_{suffix}")


def relink_project(
    source_path: str | Path,
    target_platform: str,
    config: dict,
    windows_style: str | None = None,
    output_path: str | Path | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> OperationReport:
    xml_text = read_prproj_xml(source_path)
    mappings = build_mappings(config)
    style = windows_style or config.get("preferred_windows_style", "unc")

    if target_platform == "windows":
        transform = lambda value: convert_path_to_windows(value, mappings, style)
        suffix = "Win"
    elif target_platform == "mac":
        transform = lambda value: convert_path_to_mac(value, mappings)
        suffix = "Mac"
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
    final_output = Path(output_path) if output_path else build_output_path(source_path, suffix)
    write_prproj_xml(updated_xml, final_output)

    warnings = []
    if not changed:
        warnings.append("No path values were rewritten.")
    if unmatched:
        warnings.append("Some detected roots were not configured and were left unchanged.")

    return OperationReport(
        source_path=str(source_path),
        output_path=str(final_output),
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

    xml_text = read_prproj_xml(source_path)

    def transform(value: str) -> tuple[str, str | None, str | None]:
        for normalized_source_root in normalized_source_roots:
            relative_parts = _extract_relative_parts(value, normalized_source_root)
            if relative_parts is None:
                continue
            folder_type = _folder_type_from_path(normalized_source_root)
            if folder_type == "01_Data":
                target_root = normalized_media_target_root
            elif folder_type == "02_剪辑目录":
                target_root = normalized_project_target_root
            else:
                target_root = ""
            if not target_root:
                return value, None, None
            rebuilt = _build_target_path(target_root, relative_parts)
            if rebuilt == value:
                return value, None, None
            return rebuilt, f"{normalized_source_root} -> {target_root}", None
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

    final_output = Path(output_path) if output_path else build_output_path(source_path, "ManualRelink")
    write_prproj_xml(updated_xml, final_output)

    warnings = []
    if not changed:
        warnings.append("No 01_Data or 02_剪辑目录 paths matched the selected source roots.")

    return OperationReport(
        source_path=str(source_path),
        output_path=str(final_output),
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


def downgrade_project(
    source_path: str | Path,
    target_version: str,
    output_path: str | Path | None = None,
    progress_callback: Callable[[dict], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> OperationReport:
    rule = DOWNGRADE_RULES.get(target_version)
    if not rule:
        raise ValueError(f"Unsupported downgrade target: {target_version}")

    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")

    xml_text = read_prproj_xml(source_path)
    version_before = get_project_schema_version(xml_text)
    changed_paths = 0
    warnings: list[str] = []

    if progress_callback:
        progress_callback({"stage": f"downgrade:{target_version}", "processed": 0, "total": 1})

    updated_xml, replacements = PROJECT_TAG_RE.subn(
        rf"\g<1>{rule['project_version']}\g<3>",
        xml_text,
        count=1,
    )
    changed_paths += replacements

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
        warnings.append("Main project schema version marker was not found.")

    if should_cancel and should_cancel():
        raise OperationCancelled("Operation stopped by user.")
    final_output = Path(output_path) if output_path else build_output_path(source_path, target_version)
    write_prproj_xml(updated_xml, final_output)
    if progress_callback:
        progress_callback({"stage": f"downgrade:{target_version}", "processed": 1, "total": 1})

    warnings.append(
        "Version rewrite only. This is not a true lossless downgrade."
    )
    warnings.append(
        "On the first open, Premiere may warn that the project needs repair or looks damaged. "
        "If Premiere continues and then saves successfully, this is expected for the current version-gate rewrite approach."
    )
    warnings.append(
        "Open the result in Premiere Pro 2020, let Premiere repair/save if prompted, then verify sequences manually."
    )
    return OperationReport(
        source_path=str(source_path),
        output_path=str(final_output),
        operation=f"downgrade:{target_version}",
        changed_paths=changed_paths,
        unchanged_paths=0,
        path_mode="version",
        warnings=warnings,
        project_version_before=version_before,
        project_version_after=get_project_schema_version(updated_xml),
    )
