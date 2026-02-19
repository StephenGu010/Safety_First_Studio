from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.app_controller import AppController


class TerminalWidget(QWidget):
    output_line = Signal(str)

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._file_path: Optional[Path] = None
        self._history: List[str] = []
        self._history_index = -1

        self._build_ui()
        self._bind_shortcuts()
        self.output_line.connect(self._append_output)
        self.controller.set_terminal_output_callback(self._on_runtime_output)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)
        root.setContentsMargins(6, 6, 6, 6)

        tool_file = QHBoxLayout()
        self.edt_script_path = QLineEdit()
        self.edt_script_path.setReadOnly(True)
        self.btn_new = QPushButton("New")
        self.btn_open = QPushButton("Open")
        self.btn_save = QPushButton("Save")
        self.btn_save_as = QPushButton("Save As")
        tool_file.addWidget(QLabel("File"))
        tool_file.addWidget(self.edt_script_path, 1)
        tool_file.addWidget(self.btn_new)
        tool_file.addWidget(self.btn_open)
        tool_file.addWidget(self.btn_save)
        tool_file.addWidget(self.btn_save_as)

        tool_run = QHBoxLayout()
        terminal_cfg = self.controller.config.get("terminal", {})
        self.edt_python_cmd = QLineEdit(str(terminal_cfg.get("python_cmd", "python3")))
        self.btn_run = QPushButton("Run Script")
        self.btn_stop = QPushButton("Stop Script")
        self.btn_ctrl_c = QPushButton("Ctrl+C")
        self.btn_clear_output = QPushButton("Clear")
        tool_run.addWidget(QLabel("Python"))
        tool_run.addWidget(self.edt_python_cmd, 1)
        tool_run.addWidget(self.btn_run)
        tool_run.addWidget(self.btn_stop)
        tool_run.addWidget(self.btn_ctrl_c)
        tool_run.addWidget(self.btn_clear_output)

        splitter = QSplitter(Qt.Vertical, self)
        self.script_editor = QPlainTextEdit()
        self.script_editor.setObjectName("scriptEditor")
        self.script_editor.setPlaceholderText("Write your .py script here...")
        self.script_editor.document().setMaximumBlockCount(20000)

        self.output_view = QPlainTextEdit()
        self.output_view.setObjectName("terminalOutput")
        self.output_view.setReadOnly(True)
        self.output_view.setPlaceholderText("Shell and script outputs...")
        self.output_view.setMaximumBlockCount(30000)

        splitter.addWidget(self.script_editor)
        splitter.addWidget(self.output_view)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        self.lbl_status = QLabel("Ready")
        self.lbl_status.setObjectName("terminalStatus")

        input_row = QHBoxLayout()
        self.edt_terminal_input = QLineEdit()
        self.edt_terminal_input.setPlaceholderText("Enter bash command and press Enter")
        self.edt_terminal_input.installEventFilter(self)
        self.btn_send = QPushButton("Send")
        input_row.addWidget(self.edt_terminal_input, 1)
        input_row.addWidget(self.btn_send)

        root.addLayout(tool_file)
        root.addLayout(tool_run)
        root.addWidget(splitter, 1)
        root.addWidget(self.lbl_status)
        root.addLayout(input_row)

        self.btn_new.clicked.connect(self._on_new_file)
        self.btn_open.clicked.connect(self._on_open_file)
        self.btn_save.clicked.connect(self._on_save_file)
        self.btn_save_as.clicked.connect(self._on_save_as_file)
        self.btn_run.clicked.connect(self._on_run_script)
        self.btn_stop.clicked.connect(self._on_stop_script)
        self.btn_send.clicked.connect(self._on_send_shell_command)
        self.edt_terminal_input.returnPressed.connect(self._on_send_shell_command)
        self.btn_ctrl_c.clicked.connect(self._on_ctrl_c)
        self.btn_clear_output.clicked.connect(self.output_view.clear)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._on_save_file)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self._on_save_as_file)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._on_open_file)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._on_new_file)
        QShortcut(QKeySequence("F5"), self, activated=self._on_run_script)
        QShortcut(QKeySequence("Shift+F5"), self, activated=self._on_stop_script)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.output_view.clear)

    def _set_status(self, text: str) -> None:
        self.lbl_status.setText(text)

    def _timestamp(self) -> str:
        return datetime.now().strftime("%H:%M:%S.%f")[:-3]

    def _append_output(self, line: str) -> None:
        self.output_view.appendPlainText(line)
        self.output_view.verticalScrollBar().setValue(self.output_view.verticalScrollBar().maximum())
        if "process exit code" in line:
            self._set_status("Script finished")

    def _on_runtime_output(self, line: str) -> None:
        self.output_line.emit(f"{self._timestamp()} {line}")

    def _confirm_discard_if_dirty(self) -> bool:
        if not self.script_editor.document().isModified():
            return True
        ret = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Script has unsaved changes. Discard and continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return ret == QMessageBox.Yes

    def _update_file_path(self, path: Path | None) -> None:
        self._file_path = path
        self.edt_script_path.setText(str(path) if path else "")
        self.script_editor.document().setModified(False)

    def _on_new_file(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        self.script_editor.clear()
        self._update_file_path(None)
        self._set_status("New script")

    def _on_open_file(self) -> None:
        if not self._confirm_discard_if_dirty():
            return
        scripts_dir = str(self.controller.config.get("terminal", {}).get("scripts_dir", "scripts")).strip() or "scripts"
        path, _ = QFileDialog.getOpenFileName(self, "Open Python Script", scripts_dir, "Python (*.py)")
        if not path:
            return
        p = Path(path)
        text = p.read_text(encoding="utf-8")
        self.script_editor.setPlainText(text)
        self._update_file_path(p)
        self._set_status(f"Opened: {p.name}")

    def _save_to_path(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.script_editor.toPlainText(), encoding="utf-8")
        self._update_file_path(path)
        self._set_status(f"Saved: {path.name}")

    def _on_save_file(self) -> None:
        if self._file_path is None:
            self._on_save_as_file()
            return
        self._save_to_path(self._file_path)

    def _on_save_as_file(self) -> None:
        scripts_dir = str(self.controller.config.get("terminal", {}).get("scripts_dir", "scripts")).strip() or "scripts"
        path, _ = QFileDialog.getSaveFileName(self, "Save Python Script", scripts_dir, "Python (*.py)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".py":
            target = target.with_suffix(".py")
        self._save_to_path(target)

    def _ensure_saved(self) -> Optional[Path]:
        if self._file_path is None:
            self._on_save_as_file()
            if self._file_path is None:
                return None
        elif self.script_editor.document().isModified():
            self._on_save_file()
        return self._file_path

    def _on_run_script(self) -> None:
        try:
            path = self._ensure_saved()
            if path is None:
                return
            python_cmd = self.edt_python_cmd.text().strip() or "python3"
            self.controller.config["terminal"]["python_cmd"] = python_cmd
            self.controller.start_terminal_script(str(path), python_cmd=python_cmd)
            self.output_line.emit(f"{self._timestamp()} [UI] running script: {path}")
            self._set_status(f"Running: {path.name}")
        except Exception as exc:
            self._set_status("Run failed")
            QMessageBox.critical(self, "Run Script Failed", str(exc))

    def _on_stop_script(self) -> None:
        try:
            interrupted = self.controller.stop_terminal_script()
            if interrupted:
                self.output_line.emit(f"{self._timestamp()} [UI] script interrupted")
                self._set_status("Script interrupted")
        except Exception as exc:
            QMessageBox.critical(self, "Stop Script Failed", str(exc))

    def _on_send_shell_command(self) -> None:
        cmd = self.edt_terminal_input.text().strip()
        if not cmd:
            return
        try:
            self.controller.send_terminal_shell_command(cmd)
            self.output_line.emit(f"{self._timestamp()} [CMD] {cmd}")
            self._history.append(cmd)
            self._history_index = len(self._history)
            self.edt_terminal_input.clear()
            self._set_status(f"CMD sent: {cmd}")
        except Exception as exc:
            self.output_line.emit(f"{self._timestamp()} [ERR] {exc}")

    def _on_ctrl_c(self) -> None:
        try:
            self.controller.send_terminal_ctrl_c()
            self.output_line.emit(f"{self._timestamp()} [UI] Ctrl+C sent")
            self._set_status("Ctrl+C sent")
        except Exception as exc:
            self.output_line.emit(f"{self._timestamp()} [ERR] {exc}")

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.edt_terminal_input and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Up:
                if self._history:
                    self._history_index = max(0, self._history_index - 1)
                    self.edt_terminal_input.setText(self._history[self._history_index])
                return True
            if event.key() == Qt.Key_Down:
                if self._history:
                    self._history_index = min(len(self._history), self._history_index + 1)
                    if self._history_index >= len(self._history):
                        self.edt_terminal_input.clear()
                    else:
                        self.edt_terminal_input.setText(self._history[self._history_index])
                return True
            if event.key() == Qt.Key_C and (event.modifiers() & Qt.ControlModifier):
                self._on_ctrl_c()
                return True
        return super().eventFilter(obj, event)

    def dispose(self) -> None:
        try:
            self.controller.set_terminal_output_callback(None)
        except Exception:
            pass
