"""自检：本地 ASR 是否能跑通。

用法:
  python -m tools.selftest_asr              # 用系统 TTS 合成一句中文再识别
  python -m tools.selftest_asr sample.wav   # 识别指定 wav
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config as C  # noqa: E402
from src.asr import build_asr  # noqa: E402
from src.audio import TARGET_SR, resample  # noqa: E402

TEXT = "你好，请先做一个简单的自我介绍，然后说说你们线上缓存是怎么做的。"


def synth(text: str, out: Path) -> list[str]:
    import win32com.client as wc  # type: ignore

    sp = wc.Dispatch("SAPI.SpVoice")
    names = [v.GetDescription() for v in sp.GetVoices()]
    for v in sp.GetVoices():
        d = v.GetDescription()
        if any(k in d for k in ("Chinese", "中文", "Huihui", "Xiaoxiao", "Kangkang")):
            sp.Voice = v
            break
    stream = wc.Dispatch("SAPI.SpFileStream")
    stream.Open(str(out), 3)  # SSFMCreateForWrite
    sp.AudioOutputStream = stream
    sp.Speak(text)
    stream.Close()
    return names


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    print(f"[wav] {sr}Hz ch={ch} {data.size / sr:.2f}s")
    return resample(data, sr, TARGET_SR) if sr != TARGET_SR else data


def main() -> int:
    cfg = C.load_config()
    argv = sys.argv[1:]
    if "--model" in argv:
        i = argv.index("--model")
        name = argv[i + 1]
        del argv[i : i + 2]
        cfg.setdefault("asr", {}).setdefault("local", {})["model"] = name
        print(f"[cfg] 模型临时覆盖为 {name}")
    if argv:
        src = Path(argv[0])
        print(f"[speak] 使用现成文件 {src}")
    else:
        src = Path(__file__).resolve().parent.parent / "build" / "tts_sample.wav"
        src.parent.mkdir(exist_ok=True)
        voices = synth(TEXT, src)
        print("[tts] 可用语音:", "; ".join(voices))
        print(f"[tts] 合成 → {src}\n[tts] 原文: {TEXT}")

    samples = read_wav(src)
    asr = build_asr(cfg)
    print(f"[asr] {asr.name}")
    print("[asr] 结果:", asr.transcribe(samples))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())