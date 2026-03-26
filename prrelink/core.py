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
    rewritten_roots: dict[str, int] = field(default_factory=dict)
    unmatched_roots: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    project_version_before: str | None = None
    project_version_after: str | None = None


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


def detect_root(path_value: str) -> str:
    value = path_value.strip()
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
        warnings=warnings,
        project_version_before=version_before,
        project_version_after=get_project_schema_version(updated_xml),
    )
