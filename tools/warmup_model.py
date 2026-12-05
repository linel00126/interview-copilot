"""预下载并预热语音模型，避免面试开场才卡在下载。

用法:
  python -m tools.warmup_model            # 下载 config.yaml 里配的模型
  python -m tools.warmup_model small      # 临时指定模型
不出声、不弹窗，只做「下载 + 加载 + 一次空推理」。
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

# 和 src/asr.py 一套：下载权重走国内镜像（有系统环境变量就以系统为准）
for _k, _v in (
    ("HF_ENDPOINT", "https://hf-mirror.com"),
    ("HF_HUB_DISABLE_XET", "1"),
    ("HF_HUB_DISABLE_SYMLINKS_WARNING", "1"),
    ("HF_HUB_ETAG_TIMEOUT", "30"),
    ("HF_HUB_DOWNLOAD_TIMEOUT", "60"),
):
    os.environ.setdefault(_k, _v)

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config as C  # noqa: E402


def main() -> int:
    cfg = C.load_config()
    if len(sys.argv) > 1:
        cfg.setdefault("asr", {}).setdefault("local", {})["model"] = sys.argv[1]

    name = C.get_str(cfg, "asr.local.model", "small")
    provider = C.get_str(cfg, "asr.provider", "local").lower()
    if provider != "local":
        print(f"[warmup] asr.provider={provider}，使用云端识别，无需下载模型")
        return 0

    print(f"[warmup] 目标模型 {name}（首次需要下载，模型源 {os.environ.get('HF_ENDPOINT')}）", flush=True)
    t0 = time.time()
    from src.asr import LocalASR  # 延迟导入，避免无依赖时直接崩

    try:
        asr = LocalASR(cfg)
    except Exception as e:  # noqa: BLE001
        print(f"[warmup] 失败：{e}", flush=True)
        return 1
    load_s = time.time() - t0

    t1 = time.time()
    silent = np.zeros(16000, dtype=np.float32)
    out = asr.transcribe(silent)
    print(f"[warmup] 模型就绪 {asr.name}")
    print(f"[warmup] 加载 {load_s:.1f}s · 空推理 {(time.time() - t1):.2f}s · 输出 {out!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())