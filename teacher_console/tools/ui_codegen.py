from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Iterable, List


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolve(path: str, root: Path) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return (root / p).resolve()


def _find_uic(explicit: str) -> str:
    candidates: List[str] = []
    if explicit.strip():
        candidates.append(explicit.strip())

    which_uic = shutil.which("pyside6-uic")
    if which_uic:
        candidates.append(which_uic)

    py_dir = Path(sys.executable).resolve().parent
    candidates.extend(
        [
            str(py_dir / "pyside6-uic"),
            str(py_dir / "pyside6-uic.exe"),
            str(py_dir / "Scripts" / "pyside6-uic.exe"),
        ]
    )

    env_uic = os.environ.get("PYSIDE6_UIC", "").strip()
    if env_uic:
        candidates.append(env_uic)

    for cmd in candidates:
        if cmd and Path(cmd).exists():
            return cmd

    uniq = [c for i, c in enumerate(candidates) if c and c not in candidates[:i]]
    raise RuntimeError(
        "Cannot find pyside6-uic. Checked: "
        + (", ".join(uniq) if uniq else "<none>")
    )


def _iter_ui_files(forms_dir: Path, selected: Iterable[str]) -> List[Path]:
    chosen = [v.strip() for v in selected if v.strip()]
    if chosen:
        files = [Path(v).resolve() for v in chosen]
    else:
        files = sorted(forms_dir.glob("*.ui"))
    return [f for f in files if f.exists() and f.is_file()]


def _gen_name(ui_file: Path) -> str:
    return f"ui_{ui_file.stem}.py"


def _compile_one(uic_cmd: str, src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [uic_cmd, str(src), "-o", str(dst)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        details = (proc.stdout or "") + "\n" + (proc.stderr or "")
        details = details.strip()[-400:]
        raise RuntimeError(f"uic failed for {src.name}: {details}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile Qt .ui files into Python modules")
    parser.add_argument("--root", default=str(_project_root()), help="Project root")
    parser.add_argument("--forms-dir", default="teacher_console/ui/forms", help="Directory containing .ui files")
    parser.add_argument("--gen-dir", default="teacher_console/ui/gen", help="Output directory for generated .py files")
    parser.add_argument("--uic", default="", help="Explicit pyside6-uic path")
    parser.add_argument(
        "--ui",
        action="append",
        default=[],
        help="Optional specific .ui file path(s). Can be repeated.",
    )
    args = parser.parse_args()

    root = _resolve(args.root, _project_root())
    forms_dir = _resolve(args.forms_dir, root)
    gen_dir = _resolve(args.gen_dir, root)
    if not forms_dir.exists():
        raise RuntimeError(f"forms dir not found: {forms_dir}")

    files = _iter_ui_files(forms_dir, args.ui)
    if not files:
        raise RuntimeError(f"no .ui files found in {forms_dir}")

    uic_cmd = _find_uic(args.uic)
    print(f"[ui_codegen] root={root}")
    print(f"[ui_codegen] uic={uic_cmd}")
    print(f"[ui_codegen] forms={forms_dir}")
    print(f"[ui_codegen] gen={gen_dir}")

    for src in files:
        dst = gen_dir / _gen_name(src)
        _compile_one(uic_cmd, src, dst)
        print(f"[ui_codegen] generated: {dst}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
