"""剪贴板监听：面试官把题贴到聊天框 / 文档里，你一复制就直接出答案。

比读屏更划算的一条路：文字是干净的，没有 OCR 损耗，token 只有几十个。
用轮询而不是 dataChanged 信号——Windows 上一堆剪贴板管理器会让 dataChanged
重复触发好几次，轮询反而稳。
"""
from __future__ import annotations

import time
from collections import deque

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import config as C


class ClipWatch(QObject):
    sig_text = pyqtSignal(str)

    def __init__(self, cfg: dict, is_running=None, answer_source=None, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.is_running = is_running or (lambda: True)
        self.answer_source = answer_source or (lambda: "")
        self.enabled = C.get_bool(cfg, "clipboard.enabled", True)
        self.min_chars = max(1, C.get_int(cfg, "clipboard.min_chars", 8))
        self.max_chars = max(self.min_chars, C.get_int(cfg, "clipboard.max_chars", 800))
        self.cooldown = max(0.0, C.get_float(cfg, "clipboard.cooldown_s", 6.0))
        self.only_running = C.get_bool(cfg, "clipboard.only_running", True)
        self.interval = max(200, C.get_int(cfg, "clipboard.poll_ms", 700))

        self._last_raw = None          # 上一次看到的剪贴板原文（哪怕不达标）
        self._seen: deque[str] = deque(maxlen=12)
        self._self_texts: deque[str] = deque(maxlen=8)   # 自己复制出去的答案
        self._last_hit = 0.0
        self.hits = 0
        self._timer: QTimer | None = None

    # ---------------------------------------------------------- 生命周期
    def start(self) -> None:
        if self._timer is not None or not self.enabled:
            return
        # 先把剪贴板里已有的内容记成「已见」：否则一开监听就会把用户开面试前
        # 复制的东西当成第一道题，凭空答一题
        try:
            from PyQt6.QtWidgets import QApplication

            cb = QApplication.clipboard()
            self._last_raw = cb.text() if cb else None
        except Exception:  # noqa: BLE001
            self._last_raw = None
        self._timer = QTimer(self)
        self._timer.setInterval(self.interval)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        print(f"[clip] 监听已开（{self.min_chars}~{self.max_chars} 字，间隔 {self.interval}ms）", flush=True)

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None

    @property
    def running(self) -> bool:
        return self._timer is not None

    # ---------------------------------------------------------- 过滤
    def ignore(self, text: str) -> None:
        """把自己刚复制/生成的答案登记下来，别被当成新问题再答一遍。"""
        t = (text or "").strip()
        if t:
            self._self_texts.append(t)

    def forget(self) -> None:
        """清屏 / 换新面试时忘掉历史，同一段文字还能再触发一次。"""
        self._seen.clear()
        self._last_raw = None

    def _is_self(self, text: str) -> bool:
        low = text.lower()
        # 刚生成的答案（用户点「复制」后剪贴板里就是它），别当新问题再答一遍
        try:
            cur = str(self.answer_source() or "").strip().lower()
        except Exception:  # noqa: BLE001
            cur = ""
        if cur and (low == cur or (len(low) > 12 and low in cur)):
            return True
        for s in self._self_texts:
            sl = s.lower()
            if not sl:
                continue
            if low == sl or (len(low) > 12 and low in sl):
                return True
        return False

    def _looks_like_question(self, text: str) -> bool:
        """太短的（一个词）、纯 URL、纯数字、纯符号都放过，别乱触发。"""
        t = text.strip()
        if not t:
            return False
        if t.lower().startswith(("http://", "https://")) and " " not in t:
            return False
        if t.isdigit():
            return False
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in t)
        has_alpha = any(ch.isalpha() for ch in t)
        if not (has_cjk or has_alpha):
            return False
        # 一句话总得有 3 个以上的「实词字符」，否则大概是复制了个变量名
        meaningful = sum(1 for ch in t if ch.isalnum())
        return meaningful >= 3

    # ---------------------------------------------------------- 轮询
    def _tick(self) -> None:
        if not self.enabled:
            return
        try:
            from PyQt6.QtWidgets import QApplication

            cb = QApplication.clipboard()
            raw = cb.text() if cb else ""
        except Exception:  # noqa: BLE001
            return
        if raw == self._last_raw:
            return
        self._last_raw = raw
        text = (raw or "").strip()
        if not text or len(text) < self.min_chars or len(text) > self.max_chars:
            return
        if not self._looks_like_question(text):
            return
        if text in self._seen or self._is_self(text):
            return
        if self.only_running and not self.is_running():
            return
        now = time.time()
        if now - self._last_hit < self.cooldown:
            return
        self._last_hit = now
        self._seen.append(text)
        self.hits += 1
        head = text.replace("\n", " ")
        if len(head) > 34:
            head = head[:34] + "…"
        print(f"[clip] 捕获 {len(text)} 字：{head}", flush=True)
        self.sig_text.emit(text)