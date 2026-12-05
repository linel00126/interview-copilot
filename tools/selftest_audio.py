"""自检：验证回环采集 + VAD 断句链路是否通。

用法: python -m tools.selftest_audio
会向默认输出设备播放两段提示音，同时用回环采集抓回来并统计分段。
"""
from __future__ import annotations

import queue
import sys
import threading
import time

import numpy as np

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from src import config as C  # noqa: E402
from src.audio import LoopbackCapture  # noqa: E402


def _tone(seconds: float, sr: int = 48000, amp: float = 0.25, freq: float = 440.0) -> np.ndarray:
    t = np.arange(int(sr * seconds)) / sr
    wave = amp * np.sin(2 * np.pi * freq * t)
    fade = int(sr * 0.03)
    if fade and wave.size > 2 * fade:
        ramp = np.linspace(0, 1, fade)
        wave[:fade] *= ramp
        wave[-fade:] *= ramp[::-1]
    return wave.astype(np.float32)


def main() -> int:
    cfg = C.load_config()
    q: queue.Queue = queue.Queue()

    def status(msg: str) -> None:
        print(f"[cap] {msg}")

    cap = LoopbackCapture(cfg.get("audio") or {}, q, status=status)
    cap.start()
    time.sleep(1.0)

    def beep() -> None:
        # soundcard 走 COM，任何非主线程都必须先 CoInitialize
        try:
            import pythoncom  # type: ignore

            pythoncom.CoInitialize()
        except Exception:
            pass
        import soundcard as sc

        sp = sc.default_speaker()
        print(f"[play] → {sp.name}")
        for _ in range(2):
            sp.play(_tone(1.2).reshape(-1, 1), samplerate=48000, channels=1)
            time.sleep(1.0)

    if not cap.is_alive():
        print("采集线程已退出，先解决设备问题")
        return 1

    th = threading.Thread(target=beep, daemon=True)
    th.start()
    th.join(timeout=12)
    time.sleep(1.0)
    cap.stop()
    time.sleep(0.4)

    segs = []
    while not q.empty():
        item = q.get()
        segs.append(item[0] if isinstance(item, tuple) else item)

    print(f"\n抓到分段: {len(segs)}")
    for i, s in enumerate(segs, 1):
        rms = float(np.sqrt(np.mean(s.astype(np.float32) ** 2)))
        print(f"  #{i} 长度 {s.size / 16000:.2f}s  rms={rms:.4f}")
    if not segs:
        print("没有分段：可能是静音播放（音量 0 / 输出设备不对），或 energy_threshold 偏高")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())