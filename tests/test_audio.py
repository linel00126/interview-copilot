from __future__ import annotations

import numpy as np

from src.audio import Segmenter, resample


def test_resample_lengths():
    x = np.sin(np.linspace(0, 10, 4800)).astype(np.float32)
    y = resample(x, 48000, 16000)
    assert y.dtype == np.float32
    assert 1590 <= y.size <= 1610
    assert resample(x, 16000, 16000) is not None


def test_segmenter_splits_and_discards_short():
    seg = Segmenter(
        samplerate=16000,
        chunk_ms=100,
        silence_ms=300,
        min_speech_ms=200,
        max_speech_ms=1000,
        pre_roll_ms=200,
        energy_threshold=0.01,
        adaptive_floor=False,
        voice_band=False,
    )
    tone = (np.ones(1600, dtype=np.float32) * 0.05)
    quiet = np.zeros(1600, dtype=np.float32)

    # 仅 1 帧（100ms < min_speech_ms 200ms）后静音：应丢弃
    out = []
    out.extend(seg.push(tone))
    for _ in range(3):
        out.extend(seg.push(quiet))
    assert out == []

    # 3 帧语音 + 3 帧静音：正常切出 1 段
    for _ in range(3):
        out.extend(seg.push(tone))
    for _ in range(3):
        out.extend(seg.push(quiet))
    assert len(out) == 1
    assert out[0].size >= 1600 * 3


def test_segmenter_max_speech_and_voice_band():
    seg = Segmenter(
        samplerate=16000,
        chunk_ms=100,
        silence_ms=300,
        min_speech_ms=200,
        max_speech_ms=500,
        energy_threshold=0.01,
        adaptive_floor=False,
        voice_band=True,
    )
    t = np.arange(1600) / 16000.0
    hum_60hz = (0.04 * np.sin(2 * np.pi * 60 * t)).astype(np.float32)
    voice_1khz = (0.04 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    quiet = np.zeros(1600, dtype=np.float32)

    out_hum = []
    for _ in range(6):
        out_hum.extend(seg.push(hum_60hz))
    for _ in range(4):
        out_hum.extend(seg.push(quiet))
    assert out_hum == []

    out_voice = []
    for _ in range(6):
        out_voice.extend(seg.push(voice_1khz))
    assert len(out_voice) == 1  # 超过 max_speech_ms 500ms 强制切出
    tail = seg.flush()
    assert tail is None or tail.size >= 0
