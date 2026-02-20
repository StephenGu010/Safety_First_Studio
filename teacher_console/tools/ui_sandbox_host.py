from __future__ import annotations

import argparse
from pathlib import Path

from PySide6.QtCore import QFile
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import QApplication, QMessageBox


def _workspace_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _resolve_path(raw: str, root: Path) -> Path:
    p = Path(str(raw or "").strip())
    if not p.is_absolute():
        p = (root / p).resolve()
    return p


def _apply_qss(app: QApplication, qss_path: Path) -> None:
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8", errors="ignore"))


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Load and preview .ui from ui_sandbox/prototypes")
    p.add_argument("--ui", type=str, default="ui_sandbox/prototypes/sandbox_main.ui")
    p.add_argument("--qss", type=str, default="teacher_console/ui/theme.qss")
    return p


def main() -> int:
    args = _build_arg_parser().parse_args()
    root = _workspace_root()
    ui_path = _resolve_path(args.ui, root)
    qss_path = _resolve_path(args.qss, root)

    app = QApplication([])
    _apply_qss(app, qss_path)

    if not ui_path.exists():
        QMessageBox.critical(None, "UI Sandbox Host", f"UI file not found:\n{ui_path}")
        return 2

    loader = QUiLoader()
    qf = QFile(str(ui_path))
    if not qf.open(QFile.ReadOnly):
        QMessageBox.critical(None, "UI Sandbox Host", f"Failed to open .ui:\n{ui_path}")
        return 3

    window = loader.load(qf)
    qf.close()
    if window is None:
        QMessageBox.critical(None, "UI Sandbox Host", "Failed to load .ui via QUiLoader.")
        return 4

    window.setWindowTitle(f"SFS UI Sandbox - {ui_path.name}")
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
