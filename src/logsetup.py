"""日志接管：把 stdout/stderr 变成「文件 + 界面」双写。

为什么要接：
  从快捷方式（pythonw）启动时根本没有控制台，print 会直接掉进黑洞；
  而 start.bat 会弹一个黑窗口，又丑。
  现在两边都不需要：所有输出同时写 logs/app.log 和主界面的「运行日志」页。
"""
from __future__ import annotations

import io
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGDIR = ROOT / "logs"
LOGFILE = LOGDIR / "app.log"
MAX_BYTES = 2 * 1024 * 1024


class _Tee(io.TextIOBase):
    def __init__(self, path: Path, emit=None, prefix: str = "") -> None:
        self.path = path
        self.emit = emit
        self.prefix = prefix
        self._buf = ""
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > MAX_BYTES:
                path.write_text("", encoding="utf-8")
        except OSError:
            pass

    # -- TextIOBase 接口
    def writable(self) -> bool:  # noqa: D401
        return True

    def write(self, s: str) -> int:
        if not isinstance(s, str):
            s = str(s)
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._line(line)
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self._line(self._buf)
            self._buf = ""

    def _line(self, line: str) -> None:
        text = f"{self.prefix}{line}" if self.prefix else line
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        if self.emit is not None:
            try:
                self.emit(text)
            except Exception:  # noqa: BLE001
                pass


_OUT: "_Tee | None" = None
_ERR: "_Tee | None" = None


def install(emit=None) -> _Tee:
    """接管 stdout/stderr。返回 out 通道；err 通道内部保存。"""
    global _OUT, _ERR
    out = _Tee(LOGFILE, emit)
    err = _Tee(LOGFILE, emit, prefix="[err] ")
    sys.stdout = out
    sys.stderr = err
    _OUT, _ERR = out, err
    try:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        out.write(f"===== {stamp} 启动 =====\n")
    except Exception:  # noqa: BLE001
        pass
    return out


def attach_ui(emit) -> None:
    """界面准备好之后再把同一路输出接到 UI（避免过早 emit 到不存在的窗口）。"""
    for tee in (_OUT, _ERR):
        if tee is not None:
            tee.emit = emit
