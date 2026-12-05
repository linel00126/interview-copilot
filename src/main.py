"""诊断命令行：列设备、探设备、单测大模型/识别。图形界面在 src/app.py。"""
from __future__ import annotations

import argparse
import queue
import sys

from . import config as C


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="interview-copilot",
        description="屏幕采集不可见的面试实时提词浮层",
    )
    ap.add_argument("-c", "--config", default=None, help="配置文件路径，默认 ./config.yaml")
    ap.add_argument("--list-devices", action="store_true", help="列出可回环采集的输出设备")
    ap.add_argument(
        "--probe-audio",
        metavar="SECONDS",
        nargs="?",
        const="1.0",
        default=None,
        help="逐个试听所有输出设备并给出能量，看自动挑选会选哪个（默认听 1 秒）",
    )
    ap.add_argument("--test-llm", metavar="QUESTION", default=None, help="只测答案生成，不开浮层")
    ap.add_argument(
        "--test-chat",
        nargs="+",
        metavar="Q",
        default=None,
        help="连问多个问题，验证上下文记忆（顺序即面试官提问顺序）",
    )
    ap.add_argument("--test-asr", metavar="SECONDS", default=None, help="录 N 秒回环音频并识别一次")
    ap.add_argument("--context", default="", help="岗位/项目背景，附加到每次提问")
    ap.add_argument("--no-hotkeys", action="store_true", help="不注册全局热键")
    return ap.parse_args(argv)


def _list_devices() -> int:
    try:
        import soundcard as sc
    except Exception as e:  # noqa: BLE001
        print(f"缺少 soundcard: {e}")
        return 1
    print("=== 输出设备（可回环采集） ===")
    for sp in sc.all_speakers():
        rate = getattr(sp, "samplerate", "?")
        print(f"  - {sp.name}  rate={rate}")
    print("\n=== 麦克风 ===")
    for m in sc.all_microphones(include_loopback=False):
        print(f"  - {m.name}")
    print("\n=== 回环麦克风 ===")
    for m in sc.all_microphones(include_loopback=True):
        print(f"  - {m.name}")
    print("\n把 config.yaml 里 audio.device 改成设备名的一部分即可指定，null 表示跟随系统默认输出。")
    return 0


def _probe_audio(cfg: dict, seconds: float) -> int:
    try:
        import pythoncom  # type: ignore

        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        import soundcard as sc  # type: ignore
    except Exception as e:  # noqa: BLE001
        print(f"缺少 soundcard: {e}")
        return 1
    from .audio import is_auto, pick_active_speaker, scan_outputs

    audio_cfg = cfg.get("audio") or {}
    ms = int(max(0.2, seconds) * 1000)
    hint = audio_cfg.get("device")
    print(f"逐个试听 {len(sc.all_speakers())} 个输出设备，每个 {ms}ms ……\n")
    rows = scan_outputs(sc, ms)
    thr = float(audio_cfg.get("probe_min_rms", 0.008))
    for name, rms in rows:
        if rms < 0:
            print(f"  {name:<44} 打不开")
        else:
            mark = "  ← 正在出声" if rms >= thr else ""
            print(f"  {name:<44} rms={rms:.4f}{mark}")
    print()
    if is_auto(hint):
        chosen = pick_active_speaker(sc, ms, thr, status=lambda m: None)
        print(f"自动挑选结果: {chosen.name}")
    else:
        print(f"config 里手动指定了 {hint!r}，不会自动挑（改成 auto 才会）")
    print(f"\n判定阈值 probe_min_rms={thr}，想更敏感就调小")
    return 0


def _test_llm(cfg: dict, question: str, context: str) -> int:
    from .llm import AnswerEngine
    from .profile import load_profile

    profile = load_profile(C.get_str(cfg, "profile.dir", "") or None, extra_context=context)
    engine = AnswerEngine(cfg, profile)
    if engine.missing_key:
        print(f"[!] 环境变量 {engine.key_env} 未设置")
    print(f"模型: {engine.model} @ {engine.base_url}")
    print(
        f"资料: 简历 {len(profile.resume)} 字 · JD {len(profile.jd)} 字 · "
        f"面经 {profile.notes_count()} 条"
    )
    notes = engine.notes_for(question)
    print(f"面经命中: {'有' if notes else '无'}\n")
    try:
        for piece in engine.stream(question):
            sys.stdout.write(piece)
            sys.stdout.flush()
    except Exception as e:  # noqa: BLE001
        print(f"\n[失败] {type(e).__name__}: {e}")
        return 1
    print(f"\n\n[首字 {engine.last_ttft:.2f}s]")
    return 0


def _test_chat(cfg: dict, questions: list[str], context: str) -> int:
    from .llm import AnswerEngine
    from .profile import load_profile

    profile = load_profile(C.get_str(cfg, "profile.dir", "") or None, extra_context=context)
    engine = AnswerEngine(cfg, profile)
    print(f"模型: {engine.model} @ {engine.base_url}")
    print(f"上下文: 最多 {engine.capacity} 轮 / {engine.context_ttl:.0f}s 后过期")
    print(f"资料: 简历 {len(profile.resume)} 字 · JD {len(profile.jd)} 字 · 面经 {profile.notes_count()} 条\n")
    for i, q in enumerate(questions, 1):
        print(f"===== 第 {i} 问: {q} =====")
        hit = engine.notes_for(q)
        if hit:
            print(f"[面经命中] {hit[:40]}…")
        try:
            answer = "".join(engine.stream(q)).strip()
        except Exception as e:  # noqa: BLE001
            print(f"[失败] {type(e).__name__}: {e}")
            return 1
        print(answer)
        print(f"[{len(answer)} 字 · 首字 {engine.last_ttft:.2f}s · 现在记着 {engine.turns} 轮]\n")
    return 0


def _test_asr(cfg: dict, seconds: float) -> int:
    import numpy as np

    from .asr import build_asr
    from .audio import LoopbackCapture

    q: queue.Queue[np.ndarray] = queue.Queue()
    cap = LoopbackCapture(cfg.get("audio") or {}, q, status=lambda m: print(f"[cap] {m}"))
    cap.start()
    print(f"采集 {seconds:.0f} 秒，请让对方（或播放器）说话…")
    try:
        first = q.get(timeout=seconds + 5)
    except queue.Empty:
        print("没抓到语音，检查音频是否在默认输出设备上播放，或调低 energy_threshold")
        cap.stop()
        return 1
    cap.stop()
    seg = first[0] if isinstance(first, tuple) else first
    asr = build_asr(cfg)
    print(f"ASR={asr.name}")
    print("识别结果:", asr.transcribe(seg))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        cfg = C.load_config(args.config)
    except Exception as e:  # noqa: BLE001
        print(f"配置加载失败: {e}")
        return 2

    if args.list_devices:
        return _list_devices()
    if args.probe_audio:
        return _probe_audio(cfg, float(args.probe_audio))
    if args.test_llm:
        return _test_llm(cfg, args.test_llm, args.context)
    if args.test_chat:
        return _test_chat(cfg, args.test_chat, args.context)
    if args.test_asr:
        return _test_asr(cfg, float(args.test_asr))

    print("没给参数。图形界面请双击 start.bat，或 python -m src.app。")
    print("自检命令：--list-devices / --probe-audio 1 / --test-llm \"问题\" / --test-asr 8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
