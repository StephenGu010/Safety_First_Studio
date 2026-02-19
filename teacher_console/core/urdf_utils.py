from __future__ import annotations

from pathlib import Path
from typing import List
import xml.etree.ElementTree as ET


def fallback_joint_names(count: int = 6) -> List[str]:
    n = max(1, int(count))
    return [f"Joint{i + 1}" for i in range(n)]


def extract_revolute_joint_names(urdf_path: str, limit: int = 6) -> List[str]:
    path = Path(urdf_path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"urdf not found: {path}")

    tree = ET.parse(str(path))
    root = tree.getroot()
    names: List[str] = []
    for joint in root.findall(".//joint"):
        jtype = str(joint.attrib.get("type", "")).strip().lower()
        if jtype not in ("revolute", "continuous"):
            continue
        name = str(joint.attrib.get("name", "")).strip()
        if not name:
            continue
        names.append(name)
        if len(names) >= limit:
            break

    if len(names) < limit:
        raise ValueError(f"urdf has only {len(names)} revolute/continuous joints, expected at least {limit}")
    return names[:limit]

