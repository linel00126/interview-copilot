from __future__ import annotations

import queue
import threading
import time
from types import SimpleNamespace

import numpy as np

from src.pipeline import Worker, hint_for


def _dummy_ui():
    class _Sig:
        def __init__(self):
            self.items = []

        def emit(self, *a):
            self.items.append(a[0] if len(a) == 1 else a)

    return SimpleNamespace(
        sig_question=_Sig(),
        sig_delta=_Sig(),
        sig_status=_Sig(),
        sig_clear=_Sig(),
        sig_busy=_Sig(),
    )


def test_unpack_and_continuation():
    arr = np.zeros(10, dtype=np.float32)
    assert Worker._unpack(arr)[0] is arr
    assert Worker._unpack((arr, 12.5)) == (arr, 12.5, "")
    assert Worker._unpack((arr, "你好", 9.0)) == (arr, 9.0, "你好")

    w = Worker({}, queue.Queue(), _dummy_ui())
    assert w._needs_more("短句。") is True
    assert w._needs_more("这是一个足够长且已经带有问号结尾的完整面试问题吗？") is False
    assert w._is_continuation("你平时用什么", "也就是说主要看场景") is True
    assert (
        w._is_continuation(
            "第一个关于大模型推理优化的问题已经讲完了吗？",
            "那第二个问题你怎么看待分布式事务的一致性与最终一致性？",
        )
        is False
    )


def test_hint_for_messages():
    assert "401" not in hint_for(RuntimeError("HTTP 401 Invalid API Key"))
    assert "Key" in hint_for(RuntimeError("401 unauthorized"))
    assert "限流" in hint_for(RuntimeError("429 rate limit"))
    assert "超时" in hint_for(TimeoutError("read timed out"))


def test_worker_asr_prefetch_and_cancel():
    ui = _dummy_ui()
    w = Worker({"audio": {"merge_s": 0.0}}, queue.Queue(), ui)
    w.asr = SimpleNamespace(name="mock", transcribe=lambda _s: "讲讲你的项目架构")

    class _MockEngine:
        model = "mock"
        missing_key = False
        key_env = "K"
        turns = 0
        profile = None
        last_ttft = 0.02
        last_cancelled = False

        def stream(self, _q, cancel_event=None):
            self.last_cancelled = False
            for i in range(8):
                if cancel_event and cancel_event.is_set():
                    self.last_cancelled = True
                    return
                yield f"词{i}"
                time.sleep(0.02)

    w.engine = _MockEngine()
    w._asr_ready.set()
    t = threading.Thread(target=w._asr_loop, daemon=True)
    t.start()

    w.q.put((np.ones(3200, dtype=np.float32) * 0.1, time.time()))
    time.sleep(0.08)
    assert w._ready_q.qsize() == 1

    threading.Timer(0.03, w.cancel_generation).start()
    w._generate("测试打断", source="手动")
    w.stop()
    assert "\n[已停止]" in ui.sig_delta.items
    assert ui.sig_busy.items == [True, False]
