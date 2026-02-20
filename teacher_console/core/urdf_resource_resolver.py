from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET


_PKG_URI_RE = re.compile(r"^package://([^/]+)/(.+)$")


@dataclass
class URDFResourcePrepareResult:
    source_urdf_path: str
    runtime_urdf_path: str
    used_fallback: bool
    package_roots: Dict[str, str] = field(default_factory=dict)
    package_from_ros: Dict[str, bool] = field(default_factory=dict)
    rewritten_uris: List[str] = field(default_factory=list)
    missing_uris: List[str] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)


def _run_shell(full_cmd: str, timeout_s: float = 3.0) -> Tuple[int, str, str]:
    shell = "/bin/bash"
    try:
        res = subprocess.run(
            [shell, "-lc", full_cmd],
            capture_output=True,
            text=True,
            timeout=max(0.5, float(timeout_s)),
        )
        return int(res.returncode), str(res.stdout or ""), str(res.stderr or "")
    except subprocess.TimeoutExpired as exc:
        return 124, str(exc.stdout or ""), f"timeout after {timeout_s}s"
    except Exception as exc:
        return 125, "", str(exc)


def _ros_pkg_prefix(setup_prefix: str, package: str, timeout_s: float) -> str:
    cmd = f"ros2 pkg prefix {package}"
    full = f"{setup_prefix} && {cmd}" if setup_prefix else cmd
    rc, out, _ = _run_shell(full, timeout_s=timeout_s)
    if rc != 0:
        return ""
    return str(out).strip().splitlines()[-1].strip() if str(out).strip() else ""


def _package_name_from_xml(package_xml_path: Path) -> str:
    try:
        text = package_xml_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    m = re.search(r"<name>\s*([^<]+)\s*</name>", text)
    if not m:
        return ""
    return str(m.group(1)).strip()


def _guess_local_package_root(urdf_path: Path, package: str) -> str:
    pkg = str(package).strip()
    if not pkg:
        return ""

    candidates: List[Path] = []
    cur = urdf_path.parent
    for _ in range(7):
        if cur in candidates:
            break
        candidates.append(cur)
        if cur.parent == cur:
            break
        cur = cur.parent

    expanded: List[Path] = []
    for base in candidates:
        expanded.append(base)
        expanded.append(base / pkg)

    for candidate in expanded:
        if not candidate.exists() or not candidate.is_dir():
            continue
        package_xml = candidate / "package.xml"
        if package_xml.exists():
            name = _package_name_from_xml(package_xml)
            if name == pkg:
                return str(candidate.resolve())
            if not name and candidate.name == pkg:
                return str(candidate.resolve())
        if candidate.name == pkg and (candidate / "meshes").exists():
            return str(candidate.resolve())
    return ""


def _iter_package_uris(root: ET.Element) -> Set[str]:
    uris: Set[str] = set()
    for elem in root.iter():
        for value in elem.attrib.values():
            text = str(value).strip()
            if _PKG_URI_RE.match(text):
                uris.add(text)
    return uris


def prepare_urdf_for_rviz_runtime(
    urdf_path: str,
    setup_prefix: str,
    runtime_dir: str,
    mode: str = "auto_fallback",
    timeout_s: float = 3.0,
) -> URDFResourcePrepareResult:
    src = Path(urdf_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"urdf not found: {src}")

    parsed = ET.parse(str(src))
    xml_root = parsed.getroot()
    uris = sorted(_iter_package_uris(xml_root))
    mode_norm = str(mode).strip().lower() or "auto_fallback"

    result = URDFResourcePrepareResult(
        source_urdf_path=str(src),
        runtime_urdf_path=str(src),
        used_fallback=False,
    )
    if not uris:
        result.diagnostics.append("no package:// uri found")
        return result

    package_names = sorted({str(_PKG_URI_RE.match(u).group(1)).strip() for u in uris if _PKG_URI_RE.match(u)})

    pkg_roots: Dict[str, str] = {}
    pkg_from_ros: Dict[str, bool] = {}
    for pkg in package_names:
        ros_prefix = _ros_pkg_prefix(setup_prefix, pkg, timeout_s=timeout_s)
        if ros_prefix:
            ros_share = Path(ros_prefix).resolve() / "share" / pkg
            if ros_share.exists():
                pkg_roots[pkg] = str(ros_share)
                pkg_from_ros[pkg] = True
                continue

        local_root = _guess_local_package_root(src, pkg)
        if local_root:
            pkg_roots[pkg] = local_root
            pkg_from_ros[pkg] = False
        else:
            pkg_from_ros[pkg] = False

    unresolved_by_ros = any(not bool(pkg_from_ros.get(pkg, False)) for pkg in package_names)
    if mode_norm not in ("auto_fallback", "strict"):
        mode_norm = "auto_fallback"

    if mode_norm == "strict" and unresolved_by_ros:
        result.package_roots = dict(pkg_roots)
        result.package_from_ros = dict(pkg_from_ros)
        result.missing_uris = list(uris)
        result.diagnostics.append("strict mode: package not resolvable from ros2 workspace")
        return result

    rewrite_required = mode_norm == "auto_fallback" and unresolved_by_ros
    rewritten: List[str] = []
    missing: List[str] = []
    if rewrite_required:
        for elem in xml_root.iter():
            for key, value in list(elem.attrib.items()):
                raw = str(value).strip()
                m = _PKG_URI_RE.match(raw)
                if not m:
                    continue
                pkg = str(m.group(1)).strip()
                rel = str(m.group(2)).strip()
                pkg_root = pkg_roots.get(pkg, "")
                if not pkg_root:
                    missing.append(raw)
                    continue
                abs_file = (Path(pkg_root) / rel).resolve()
                if not abs_file.exists():
                    missing.append(raw)
                    continue
                elem.attrib[key] = abs_file.as_uri()
                rewritten.append(raw)

        runtime_root = Path(runtime_dir).expanduser().resolve()
        runtime_root.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        runtime_urdf = runtime_root / f"runtime_urdf_{ts}.urdf"
        parsed.write(str(runtime_urdf), encoding="utf-8", xml_declaration=True)
        result.runtime_urdf_path = str(runtime_urdf)
        result.used_fallback = True

    result.package_roots = dict(pkg_roots)
    result.package_from_ros = dict(pkg_from_ros)
    result.rewritten_uris = rewritten
    result.missing_uris = missing
    if rewrite_required:
        result.diagnostics.append(
            f"fallback used: rewritten {len(rewritten)} package uri(s), missing {len(missing)}"
        )
    else:
        result.diagnostics.append("using original urdf (all package resources resolved via ros2)")
    return result
