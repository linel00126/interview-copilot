"""面试记录：每场问答与转录存成 JSON，可导出 TXT。

目录：records/<YYYYmmdd-HHMMSS>.json  +  records/<同名>.txt（导出时生成）
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stamp(t: float | None = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(t))


def _clock(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


@dataclass
class Session:
    started_at: float = field(default_factory=time.time)
    question: list[dict] = field(default_factory=list)  # {t, q, a}

    @property
    def id(self) -> str:
        return _stamp(self.started_at)


class Recorder:
    def __init__(self, directory: Path | None = None, enabled: bool = True) -> None:
        self.dir = Path(directory) if directory else ROOT / "records"
        self.enabled = enabled
        self.session = Session()
        self._saved_path: Path | None = None
        if self.enabled:
            try:
                self.dir.mkdir(exist_ok=True)
            except OSError:
                self.enabled = False

    # ---------------------------------------------------------- 写入
    def add_qa(self, question: str, answer: str) -> None:
        q = (question or "").strip()
        a = (answer or "").strip()
        if not q and not a:
            return
        self.session.question.append({"t": time.time(), "q": q, "a": a})
        self._flush()

    def _path(self) -> Path:
        """记录文件名按开始时间（秒级）：同一秒里连开两场会互相覆盖，发现被占用就加 -2、-3。"""
        if self._saved_path is not None:
            return self._saved_path
        base = self.dir / f"{self.session.id}.json"
        path, n = base, 1
        while path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                if old.get("startedAt") == self.session.started_at:
                    break                              # 就是本场自己的文件
            except Exception:  # noqa: BLE001
                pass
            n += 1
            path = self.dir / f"{self.session.id}-{n}.json"
        return path

    def _flush(self) -> None:
        if not self.enabled:
            return
        data = {
            "id": self.session.id,
            "startedAt": self.session.started_at,
            "qa": self.session.question,
        }
        try:
            path = self._path()
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            self._saved_path = path
        except OSError:
            pass

    # ---------------------------------------------------------- 导出
    def to_text(self) -> str:
        lines = [
            f"访谈记录 {self.session.id}",
            f"开始时间：{_stamp(self.session.started_at)}",
            f"问答数：{len(self.session.question)}",
            "=" * 46,
            "",
        ]
        for i, item in enumerate(self.session.question, 1):
            lines.append(f"[{i}] {_clock(item['t'])}")
            lines.append("问：" + (item.get("q") or ""))
            lines.append("答：" + (item.get("a") or ""))
            lines.append("")
        return "\n".join(lines)

    def export(self) -> Path | None:
        if not self.enabled:
            return None
        try:
            self.dir.mkdir(exist_ok=True)
            path = self.dir / f"{self.session.id}.txt"
            path.write_text(self.to_text(), encoding="utf-8")
            return path
        except OSError:
            return None


    # ---------------------------------------------------------- 统计
    @property
    def count(self) -> int:
        return len(self.session.question)

    @property
    def path(self) -> Path | None:
        return self._saved_path
