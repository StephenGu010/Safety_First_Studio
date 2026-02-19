from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional


OutputCallback = Callable[[str], None]


_ANSI_CSI_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")
_ANSI_OSC_RE = re.compile(r"\x1B\].*?(?:\x07|\x1B\\)")
_ANSI_SINGLE_RE = re.compile(r"\x1B[@-Z\\-_]")


def _strip_ansi(text: str) -> str:
    val = str(text or "").replace("\r", "")
    val = _ANSI_OSC_RE.sub("", val)
    val = _ANSI_CSI_RE.sub("", val)
    val = _ANSI_SINGLE_RE.sub("", val)
    return "".join(ch for ch in val if ch == "\n" or ch == "\t" or ord(ch) >= 32)


class TerminalRuntime:
    def __init__(
        self,
        shell_cmd: str = "/bin/bash",
        on_output: Optional[OutputCallback] = None,
        on_raw_output: Optional[OutputCallback] = None,
        clean_ansi: bool = True,
        disable_bracketed_paste: bool = True,
        simplified_prompt: bool = True,
        prompt_text: str = "sfs$ ",
    ) -> None:
        self.shell_cmd = shell_cmd or "/bin/bash"
        self._on_output: Optional[OutputCallback] = on_output
        self._on_raw_output: Optional[OutputCallback] = on_raw_output
        self._clean_ansi = bool(clean_ansi)
        self._disable_bracketed_paste = bool(disable_bracketed_paste)
        self._simplified_prompt = bool(simplified_prompt)
        self._prompt_text = str(prompt_text or "sfs$ ")

        self._lock = threading.RLock()
        self._closed = False

        self._shell_proc: Optional[subprocess.Popen] = None
        self._shell_reader_thread: Optional[threading.Thread] = None
        self._shell_master_fd: Optional[int] = None
        self._shell_use_pty = (os.name != "nt")

        self._script_proc: Optional[subprocess.Popen] = None
        self._script_reader_thread: Optional[threading.Thread] = None

        self._ensure_shell_started()

    def set_output_callback(self, callback: Optional[OutputCallback]) -> None:
        with self._lock:
            self._on_output = callback

    def set_raw_output_callback(self, callback: Optional[OutputCallback]) -> None:
        with self._lock:
            self._on_raw_output = callback

    def _emit(self, line: str, raw_line: Optional[str] = None) -> None:
        cb_clean = None
        cb_raw = None
        with self._lock:
            cb_clean = self._on_output
            cb_raw = self._on_raw_output

        raw = str(raw_line if raw_line is not None else line)
        clean = _strip_ansi(raw) if self._clean_ansi else raw

        if cb_clean:
            try:
                cb_clean(clean)
            except Exception:
                pass
        if cb_raw:
            try:
                cb_raw(raw)
            except Exception:
                pass

    def _emit_error(self, message: str) -> None:
        self._emit(f"[TERM][ERR] {message}")

    def _ensure_shell_started(self) -> None:
        with self._lock:
            if self._closed:
                return
            if self._shell_proc and self._shell_proc.poll() is None:
                return
            self._start_shell_locked()

    def _start_shell_locked(self) -> None:
        if self._shell_use_pty:
            self._start_shell_pty_locked()
            return
        self._start_shell_pipe_locked()

    def _initialize_shell_session_locked(self) -> None:
        cmds = []
        if self._disable_bracketed_paste:
            cmds.append("bind 'set enable-bracketed-paste off'")
        if self._simplified_prompt:
            prompt = self._prompt_text.replace("'", "'\\''")
            cmds.append(f"export PS1='{prompt}'")
        if not cmds:
            return
        for cmd in cmds:
            self._send_shell_text_locked(cmd + "\n")

    def _send_shell_text_locked(self, text: str) -> None:
        proc = self._shell_proc
        fd = self._shell_master_fd
        if not proc or proc.poll() is not None:
            raise RuntimeError("shell is not running")
        if self._shell_use_pty and fd is not None:
            os.write(fd, text.encode("utf-8", errors="ignore"))
            return
        if not proc.stdin:
            raise RuntimeError("shell stdin is unavailable")
        proc.stdin.write(text)
        proc.stdin.flush()

    def _start_shell_pipe_locked(self) -> None:
        cmd = [self.shell_cmd, "-i"]
        self._shell_proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        def _reader() -> None:
            proc = self._shell_proc
            if not proc or not proc.stdout:
                return
            try:
                for line in proc.stdout:
                    raw = line.rstrip("\n")
                    self._emit(f"[SH] {_strip_ansi(raw) if self._clean_ansi else raw}", raw_line=f"[SH] {raw}")
            except Exception as exc:
                self._emit_error(f"shell pipe reader failed: {exc}")

        self._shell_reader_thread = threading.Thread(target=_reader, daemon=True)
        self._shell_reader_thread.start()
        self._initialize_shell_session_locked()

    def _start_shell_pty_locked(self) -> None:
        import pty
        import select

        master_fd, slave_fd = pty.openpty()
        cmd = [self.shell_cmd, "-i"]
        self._shell_proc = subprocess.Popen(
            cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            start_new_session=True,
            close_fds=True,
        )
        os.close(slave_fd)
        self._shell_master_fd = master_fd

        def _flush_line(buf: str) -> str:
            line = buf
            raw_line = f"[SH] {line}"
            clean_line = f"[SH] {_strip_ansi(line) if self._clean_ansi else line}"
            self._emit(clean_line, raw_line=raw_line)
            return ""

        def _reader() -> None:
            fd = self._shell_master_fd
            if fd is None:
                return
            buffer = ""
            idle_ticks = 0
            while True:
                try:
                    rlist, _, _ = select.select([fd], [], [], 0.12)
                except Exception:
                    break

                if not rlist:
                    idle_ticks += 1
                    proc = self._shell_proc
                    if buffer and idle_ticks >= 2:
                        buffer = _flush_line(buffer)
                    if not proc or proc.poll() is not None:
                        break
                    continue

                idle_ticks = 0
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="ignore").replace("\r", "")
                buffer += text

                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if line or line == "":
                        _flush_line(line)

            if buffer.strip():
                _flush_line(buffer.strip())

        self._shell_reader_thread = threading.Thread(target=_reader, daemon=True)
        self._shell_reader_thread.start()
        try:
            self._initialize_shell_session_locked()
        except Exception as exc:
            self._emit_error(f"shell init failed: {exc}")

    def send_shell_command(self, text: str) -> None:
        cmd = (text or "").strip()
        if not cmd:
            return
        self._ensure_shell_started()
        with self._lock:
            try:
                self._send_shell_text_locked(f"{cmd}\n")
            except Exception as exc:
                self._emit_error(str(exc))
                raise

    def send_shell_ctrl_c(self) -> None:
        with self._lock:
            proc = self._shell_proc
            fd = self._shell_master_fd
            if not proc or proc.poll() is not None:
                return
            if self._shell_use_pty and fd is not None:
                os.write(fd, b"\x03")
                return
            try:
                proc.send_signal(signal.SIGINT)
            except Exception:
                pass

    def run_python_script(
        self,
        script_path: str,
        python_cmd: str = "python3",
        cwd: str | None = None,
        env_extra: Optional[dict[str, str]] = None,
    ) -> None:
        path = Path(script_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"script not found: {path}")
        if path.suffix.lower() != ".py":
            raise ValueError("only .py script is supported")

        self.stop_script_soft_then_hard(timeout_s=0.2)

        cmd_parts = shlex.split((python_cmd or "python3").strip()) + [str(path)]
        workdir = cwd if cwd else str(path.parent)
        env = os.environ.copy()
        if env_extra:
            env.update({str(k): str(v) for k, v in env_extra.items()})

        popen_kwargs = dict(
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=workdir,
            env=env,
        )
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        self._script_proc = subprocess.Popen(cmd_parts, **popen_kwargs)

        def _reader() -> None:
            proc = self._script_proc
            if not proc or not proc.stdout:
                return
            try:
                for line in proc.stdout:
                    raw = line.rstrip("\n")
                    self._emit(f"[PY] {_strip_ansi(raw) if self._clean_ansi else raw}", raw_line=f"[PY] {raw}")
            except Exception as exc:
                self._emit_error(f"script reader failed: {exc}")
            code = proc.poll()
            if code is not None:
                self._emit(f"[PY] process exit code: {code}")

        self._script_reader_thread = threading.Thread(target=_reader, daemon=True)
        self._script_reader_thread.start()

    def is_script_running(self) -> bool:
        proc = self._script_proc
        return bool(proc and proc.poll() is None)

    def stop_script_soft_then_hard(self, timeout_s: float = 1.5) -> bool:
        proc = self._script_proc
        if not proc or proc.poll() is not None:
            return False

        had_running_script = True
        timeout_s = max(0.1, float(timeout_s))

        try:
            if os.name == "nt":
                try:
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                except Exception:
                    proc.terminate()
            else:
                os.killpg(proc.pid, signal.SIGINT)
        except Exception:
            pass

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(0.05)

        if proc.poll() is None:
            try:
                if os.name == "nt":
                    proc.kill()
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass

        return had_running_script

    def close(self) -> None:
        with self._lock:
            self._closed = True

        self.stop_script_soft_then_hard(timeout_s=0.8)
        self._stop_shell()

    def _stop_shell(self) -> None:
        with self._lock:
            proc = self._shell_proc
            fd = self._shell_master_fd
            self._shell_proc = None
            self._shell_master_fd = None

        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                pass
