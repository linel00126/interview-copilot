"""一场面试的运行时：资料 → 采集 → 识别 → 生成 → 记录。

主界面（app.py）和命令行（main.py）共用这一层，避免两套逻辑跑偏。
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Callable

from . import config as C
from .audio import LoopbackCapture
from .pipeline import Worker
from .profile import Profile, load_profile
from .records import Recorder


class Session:
    def __init__(
        self,
        cfg: dict,
        ui,
        context: str = "",
        status: Callable[[str], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.ui = ui
        self.context = context
        self.status = status or (lambda _m: None)
        self.profile: Profile = load_profile(
            C.get_str(cfg, "profile.dir", "") or None, extra_context=context
        )
        self.recorder = Recorder(
            C.get_str(cfg, "records.dir", "") or None,
            enabled=C.get_bool(cfg, "records.enabled", True),
        )
        self.seg_q: "queue.Queue" = queue.Queue()
        self.capture: LoopbackCapture | None = None
        self.worker: Worker | None = None
        self.device_hint: str | None = None

    # ---------------------------------------------------------- 生命周期
    @property
    def running(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def start(self, device_hint: str | None = None, capture: bool = True) -> None:
        if self.running:
            return
        if device_hint is not None:
            self.device_hint = device_hint
        acfg = dict(self.cfg.get("audio") or {})
        if self.device_hint is not None:
            acfg["device"] = self.device_hint or "auto"

        self.capture = (
            LoopbackCapture(
                acfg,
                self.seg_q,
                status=self.status,
                level_cb=lambda rms: self.ui.sig_level.emit(rms),
            )
            if capture
            else None
        )
        self.worker = Worker(
            self.cfg,
            self.seg_q,
            self.ui,
            profile=self.profile,
            recorder=self.recorder,
            context=self.context,
        )
        self.worker.auto_answer = getattr(self.ui, "auto_answer", True)
        self.worker.start()
        if self.capture:
            self.capture.start()

    def feed_files(self, paths, gap_s: float = 2.5) -> int:
        """把 wav 当「对方说的话」喂进流水线：不播声音、不占设备，只走 识别→作答。"""
        import wave

        import numpy as np

        if not self.worker:
            return 0
        files = [str(p) for p in paths]
        if not files:
            return 0

        def run() -> None:
            for i, p in enumerate(files):
                if self.worker is None or not self.worker.is_alive():
                    break
                try:
                    with wave.open(p, "rb") as w:
                        sr, ch = w.getframerate(), w.getnchannels()
                        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
                    x = raw.astype("float32") / 32768.0
                    if ch > 1:
                        x = x.reshape(-1, ch).mean(axis=1)
                    if sr != 16000:
                        n = int(round(len(x) * 16000 / sr))
                        x = np.interp(
                            np.linspace(0, len(x) - 1, n), np.arange(len(x)), x
                        ).astype("float32")
                except Exception as e:  # noqa: BLE001
                    print(f"[feed] 读不了 {p}: {e}", flush=True)
                    continue
                print(f"[feed] 第 {i + 1}/{len(files)} 段 {len(x) / 16000:.1f}s ← {Path(p).name}", flush=True)
                self.seg_q.put((x, time.time()))
                time.sleep(max(0.0, gap_s))

        threading.Thread(target=run, daemon=True, name="feed").start()
        return len(files)

    def stop(self) -> None:
        if self.capture:
            self.capture.stop()
        if self.worker:
            self.worker.stop()
        self.capture = None
        self.worker = None

    def restart_capture(self, hint: str) -> None:
        self.device_hint = hint or "auto"
        if not self.running:
            return
        self.stop()
        self.start()

    # ---------------------------------------------------------- 数据
    def reload_profile(self) -> Profile:
        self.profile = load_profile(
            C.get_str(self.cfg, "profile.dir", "") or None, extra_context=self.context
        )
        if self.worker:
            self.worker.reload_profile(self.profile)
        return self.profile

    def export(self):
        return self.recorder.export()

    def ask_text(self, text: str) -> None:
        if self.worker:
            self.worker.ask_text(text)

    def answer_latest(self) -> None:
        if self.worker:
            self.worker.answer_latest()

    def reanswer(self, n: int) -> None:
        if self.worker:
            self.worker.reanswer(n)

    def solve_screen(self, hint: str = "") -> None:
        if self.worker:
            self.worker.solve_screen(hint)
        else:
            self.status("还没开始面试，读屏不可用（先点开始）")

    def stop_generating(self) -> bool:
        return self.worker.cancel_generation() if self.worker else False

    def reload_backends(self, cfg: dict | None = None) -> bool:
        """界面改了 Key/模型后热更新；返回 False 表示当前没在跑（下次开始自然生效）。"""
        if cfg is not None:
            self.cfg = cfg
        if not self.worker:
            return False
        self.worker.reload_backends(self.cfg)
        return True

    def reset_context(self) -> int:
        return self.worker.reset_context() if self.worker else 0

    def stats(self) -> dict:
        p = self.profile
        return {
            "resume": len(p.resume),
            "jd": len(p.jd),
            "notes": p.notes_count(),
            "records": self.recorder.count,
            "errors": list(p.errors),
        }