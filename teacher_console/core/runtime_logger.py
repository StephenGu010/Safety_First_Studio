from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import RLock
from typing import Dict, Optional


class RuntimeLogger:
    def __init__(self, root_dir: Path, cfg: Optional[Dict] = None) -> None:
        cfg = cfg or {}
        self._enabled = bool(cfg.get("enable", True))
        self._prefix = str(cfg.get("file_prefix", "safety_first_studio")).strip() or "safety_first_studio"
        self._max_files = max(1, int(cfg.get("max_files", 10)))
        rel_dir = str(cfg.get("dir", "logs")).strip() or "logs"
        self._log_dir = (Path(root_dir).resolve() / rel_dir).resolve()
        self._lock = RLock()
        self._file_path: Optional[Path] = None

        if self._enabled:
            self._log_dir.mkdir(parents=True, exist_ok=True)
            self._rotate_files_locked()
            now = datetime.now().strftime("%Y%m%d_%H%M%S")
            self._file_path = self._log_dir / f"{self._prefix}_{now}.log"
            self._write_line_locked(self._format("INFO", "LOGGER", f"log started: {self._file_path}"))

    def _rotate_files_locked(self) -> None:
        files = sorted(self._log_dir.glob(f"{self._prefix}_*.log"), key=lambda p: p.stat().st_mtime)
        overflow = len(files) - (self._max_files - 1)
        if overflow <= 0:
            return
        for p in files[:overflow]:
            try:
                p.unlink()
            except Exception:
                continue

    @staticmethod
    def _format(level: str, source: str, message: str) -> str:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        lv = str(level or "INFO").upper()
        src = str(source or "APP").upper()
        msg = str(message or "")
        return f"{ts} [{lv}] [{src}] {msg}"

    def _write_line_locked(self, line: str) -> None:
        if not self._enabled or self._file_path is None:
            return
        try:
            with self._file_path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def log(self, level: str, source: str, message: str) -> str:
        line = self._format(level, source, message)
        with self._lock:
            self._write_line_locked(line)
        return line

    def log_file_path(self) -> str:
        with self._lock:
            return str(self._file_path) if self._file_path else ""
