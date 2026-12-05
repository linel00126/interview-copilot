"""系统回环（loopback）音频采集 + 能量 VAD 断句。

关键点：用 WASAPI loopback 抓「默认输出设备」正在播放的声音，
麦克风完全不参与，所以自己的说话声不会污染识别结果。
"""
from __future__ import annotations

import collections
import queue
import threading
import time
from typing import Callable

import numpy as np

try:  # 可选，装了就用高质量重采样
    import scipy.signal as _sig  # type: ignore
except Exception:  # pragma: no cover
    _sig = None

TARGET_SR = 16000

StatusFn = Callable[[str], None]


def _noop(_msg: str) -> None:
    pass


# ---------------------------------------------------------------- resample
def resample(x: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    if x.size == 0 or src_rate == dst_rate:
        return x.astype(np.float32, copy=False)
    if _sig is not None:
        from math import gcd

        g = gcd(int(src_rate), int(dst_rate))
        up, down = int(dst_rate) // g, int(src_rate) // g
        return _sig.resample_poly(x, up, down).astype(np.float32)
    n = int(round(x.size * float(dst_rate) / float(src_rate)))
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    t_old = np.linspace(0.0, 1.0, x.size, endpoint=False)
    t_new = np.linspace(0.0, 1.0, n, endpoint=False)
    return np.interp(t_new, t_old, x).astype(np.float32)


# ---------------------------------------------------------------- segmenter
class Segmenter:
    """把连续的 16k 单声道 float32 帧切成「一句话」。"""

    def __init__(
        self,
        samplerate: int = TARGET_SR,
        chunk_ms: int = 100,
        silence_ms: int = 800,
        min_speech_ms: int = 350,
        max_speech_ms: int = 22000,
        pre_roll_ms: int = 300,
        energy_threshold: float = 0.007,
        adaptive_floor: bool = True,
        voice_band: bool = True,
    ) -> None:
        self.sr = samplerate
        self.chunk_ms = chunk_ms
        self.silence_frames = max(1, int(round(silence_ms / chunk_ms)))
        self.min_voiced_frames = max(1, int(round(min_speech_ms / chunk_ms)))
        self.max_frames = max(2, int(round(max_speech_ms / chunk_ms)))
        self.threshold = max(1e-5, float(energy_threshold))
        self.adaptive = bool(adaptive_floor)
        self._sos = None
        self._sos_zi = None
        if voice_band and _sig is not None and self.sr >= 8000:
            high = min(3400.0, self.sr * 0.45)
            if high > 350.0:
                self._sos = _sig.butter(2, [300.0, high], btype="bandpass", fs=self.sr, output="sos")
                self._sos_zi = np.zeros((self._sos.shape[0], 2), dtype=np.float64)

        pre_frames = max(1, int(round(pre_roll_ms / chunk_ms)))
        self._pre: collections.deque[np.ndarray] = collections.deque(maxlen=pre_frames)

        self._buf: list[np.ndarray] = []
        self._in_speech = False
        self._silent_run = 0
        self._voiced_frames = 0
        self._noise_floor = self.threshold * 0.4

    # -- 噪声基线自适应：慢升快降，避免把持续的空调声当成语音
    def _gate(self, rms: float) -> bool:
        if self.adaptive:
            if rms < self._noise_floor:
                self._noise_floor = 0.90 * self._noise_floor + 0.10 * rms
            else:
                self._noise_floor = 0.995 * self._noise_floor + 0.005 * rms
            self._noise_floor = float(min(max(self._noise_floor, 1e-5), 0.2))
        live_thr = max(self.threshold, self._noise_floor * 2.6)
        return rms > live_thr

    def push(self, frame: np.ndarray) -> list[np.ndarray]:
        """送入一帧，返回本次被判定结束的句子列表。"""
        out: list[np.ndarray] = []
        if frame.size == 0:
            return out
        frame = frame.astype(np.float32, copy=False)
        if self._sos is not None:
            vad_frame, self._sos_zi = _sig.sosfilt(self._sos, frame, zi=self._sos_zi)
            rms = float(np.sqrt(np.mean(vad_frame * vad_frame)) + 1e-12)
        else:
            rms = float(np.sqrt(np.mean(frame * frame)) + 1e-12)
        voiced = self._gate(rms)

        if not self._in_speech:
            self._pre.append(frame)
            if voiced:
                self._in_speech = True
                self._buf = list(self._pre)
                self._pre.clear()
                self._voiced_frames = 1
                self._silent_run = 0
            return out

        self._buf.append(frame)
        if voiced:
            self._voiced_frames += 1
            self._silent_run = 0
        else:
            self._silent_run += 1

        finished = False
        if self._silent_run >= self.silence_frames:
            finished = True
        elif len(self._buf) >= self.max_frames:
            finished = True

        if finished:
            seg = self._take()
            if seg is not None:
                out.append(seg)
        return out

    def _take(self) -> np.ndarray | None:
        buf = self._buf
        voiced = self._voiced_frames
        trailing_silence = self._silent_run
        self._buf = []
        self._in_speech = False
        self._silent_run = 0
        self._voiced_frames = 0
        self._pre.clear()

        if not buf:
            return None
        # 尾部静音只保留 200ms 余韵，避免切掉尾音
        keep_tail = max(1, int(round(200 / self.chunk_ms)))
        drop = max(0, trailing_silence - keep_tail)
        if drop:
            buf = buf[: len(buf) - drop]
        if voiced < self.min_voiced_frames:
            return None
        seg = np.concatenate(buf).astype(np.float32, copy=False)
        if seg.size < int(self.sr * 0.2):
            return None
        return seg

    def flush(self) -> np.ndarray | None:
        if not self._in_speech:
            self._pre.clear()
            return None
        return self._take()


# ---------------------------------------------------------------- capture
def _open_loopback(sc, speaker):
    """返回 (recorder, native_rate, block_frames)。"""
    last_err: Exception | None = None
    try:
        native = int(getattr(speaker, "samplerate", 0) or 0)
    except Exception:
        native = 0
    candidates = [r for r in (native, 48000, 44100, 16000) if r and r >= 8000]
    seen: set[int] = set()
    for rate in candidates:
        if rate in seen:
            continue
        seen.add(rate)
        mic = None
        for ident in (str(speaker.name), str(getattr(speaker, "id", speaker.name))):
            try:
                mic = sc.get_microphone(id=ident, include_loopback=True)
                if mic is not None:
                    break
            except Exception as e:  # noqa: BLE001
                last_err = e
        if mic is None:
            continue
        try:
            block = max(160, int(rate * 0.1))
            rec = mic.recorder(samplerate=rate, channels=1, blocksize=block)
            rec.__enter__()
            return rec, rate, block
        except Exception as e:  # noqa: BLE001
            last_err = e
            continue
    raise RuntimeError(f"打开回环录音失败: {last_err}")


# ---------------------------------------------------------------- 自动找设备
AUTO_TOKENS = {"", "auto", "default", "自动", "none", "null"}


def is_auto(hint) -> bool:
    return hint is None or str(hint).strip().lower() in AUTO_TOKENS


def _loopback_mic(sc, speaker):
    for ident in (str(speaker.name), str(getattr(speaker, "id", speaker.name))):
        try:
            mic = sc.get_microphone(id=ident, include_loopback=True)
            if mic is not None:
                return mic
        except Exception:
            continue
    return None


def measure_rms(sc, speaker, ms: int = 260) -> float:
    """在某个输出设备上听一小段，返回平均 RMS；-1 表示打不开。"""
    mic = _loopback_mic(sc, speaker)
    if mic is None:
        return -1.0
    for rate in (48000, 44100, 16000):
        try:
            block = max(160, int(rate * ms / 1000))
            rec = mic.recorder(samplerate=rate, channels=1, blocksize=block)
            rec.__enter__()
            try:
                data = rec.record(numframes=block)
            finally:
                rec.__exit__(None, None, None)
            arr = np.asarray(data, dtype=np.float32)
            if arr.ndim > 1:
                arr = arr.mean(axis=1)
            if arr.size == 0:
                return 0.0
            return float(np.sqrt(np.mean(arr * arr)))
        except Exception:
            continue
    return -1.0


def scan_outputs(sc, probe_ms: int = 260) -> list[tuple[str, float]]:
    """逐个输出设备测能量，按从大到小排。谁在出声一目了然。"""
    rows: list[tuple[str, float]] = []
    for sp in sc.all_speakers():
        rows.append((str(sp.name), measure_rms(sc, sp, probe_ms)))
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows


def pick_active_speaker(
    sc,
    probe_ms: int = 260,
    min_rms: float = 0.008,
    status: StatusFn = _noop,
) -> object:
    """挑「真正在出声」的那个设备；全都没声音就退回系统默认。"""
    speakers = list(sc.all_speakers())
    if not speakers:
        raise RuntimeError("系统里没有任何输出设备（扬声器/耳机）")
    by_name = {str(sp.name): sp for sp in speakers}

    rows = scan_outputs(sc, probe_ms)
    for name, rms in rows:
        if rms < 0:
            status(f"  探测 {name}: 打不开")
        else:
            status(f"  探测 {name}: rms={rms:.4f}{'  ← 有声音' if rms >= min_rms else ''}")

    loud = [(n, r) for n, r in rows if r >= min_rms]
    if loud:
        name = loud[0][0]
        status(f"自动选中: {name}（rms={loud[0][1]:.4f}）")
        return by_name[name]

    try:
        sp = sc.default_speaker()
    except Exception:
        sp = speakers[0]
    status(f"暂时没有设备在出声，先用系统默认: {sp.name}")
    return sp


class LoopbackCapture(threading.Thread):
    """后台线程：持续读回环音频 → 断句 → 放入 out_queue。"""

    def __init__(
        self,
        audio_cfg: dict,
        out_queue: "queue.Queue[np.ndarray]",
        status: StatusFn = _noop,
        level_cb: Callable[[float], None] | None = None,
    ) -> None:
        super().__init__(daemon=True, name="loopback-capture")
        self.cfg = audio_cfg or {}
        self.out = out_queue
        self.status = status
        self.level_cb = level_cb
        self._last_level_at = 0.0
        self._stop_evt = threading.Event()
        # 自动选设备 + 中途跟随
        self.auto_select = is_auto(self.cfg.get("device"))
        self.probe_ms = int(self.cfg.get("probe_ms", 260))
        self.probe_min_rms = float(self.cfg.get("probe_min_rms", 0.008))
        self.auto_switch = bool(self.cfg.get("auto_switch", True))
        self.recheck_s = float(self.cfg.get("recheck_s", 25))
        self.active_name = ""
        self._last_recheck = 0.0
        self._rms_ema = 0.0
        self._seg = Segmenter(
            samplerate=TARGET_SR,
            chunk_ms=int(self.cfg.get("chunk_ms", 100)),
            silence_ms=int(self.cfg.get("silence_ms", 800)),
            min_speech_ms=int(self.cfg.get("min_speech_ms", 350)),
            max_speech_ms=int(self.cfg.get("max_speech_ms", 22000)),
            pre_roll_ms=int(self.cfg.get("pre_roll_ms", 300)),
            energy_threshold=float(self.cfg.get("energy_threshold", 0.007)),
            adaptive_floor=bool(self.cfg.get("adaptive_floor", True)),
            voice_band=bool(self.cfg.get("voice_band", True)),
        )

    def stop(self) -> None:
        self._stop_evt.set()
        if self.is_alive():
            self.join(timeout=2.0)   # 等线程真退出，别让它在 Qt 对象销毁后再回调

    # -- 供 UI 调参

    # -- 设备选择
    def _resolve_device(self, sc):
        hint = self.cfg.get("device")
        if not is_auto(hint):
            h = str(hint).strip().lower()
            for sp in sc.all_speakers():
                if h in str(sp.name).lower():
                    self.active_name = str(sp.name)
                    self.status(f"按配置选中: {sp.name}")
                    return sp
            self.status(f"配置里的设备 {hint!r} 没找到，改为自动挑选")
        sp = pick_active_speaker(sc, self.probe_ms, self.probe_min_rms, self.status)
        self.active_name = str(sp.name)
        return sp

    def _find_other(self, sc, current_name: str):
        """当前设备没声音时，看看别的设备是不是在播东西。"""
        try:
            pairs = [(str(s.name), s) for s in sc.all_speakers()]
        except Exception:
            return None
        best, best_rms = None, 0.0
        for name, sp in pairs:
            if name == current_name:
                continue
            rms = measure_rms(sc, sp, self.probe_ms)
            if rms > best_rms:
                best, best_rms = sp, rms
        if best is not None and best_rms >= self.probe_min_rms:
            self.status(f"更活跃的设备: {best.name} rms={best_rms:.4f}")
            return best
        return None

    def run(self) -> None:  # noqa: C901
        try:
            import pythoncom  # type: ignore
            pythoncom.CoInitialize()
        except Exception:
            pass

        try:
            import soundcard as sc  # type: ignore
        except Exception as e:  # noqa: BLE001
            self.status(f"缺少 soundcard 依赖: {e}")
            return

        try:
            speaker = self._resolve_device(sc)
        except Exception as e:  # noqa: BLE001
            self.status(f"选设备失败: {e}")
            return

        try:
            rec, native, block = _open_loopback(sc, speaker)
        except Exception as e:  # noqa: BLE001
            self.status(f"{e}")
            return

        self.status(f"回环采集中: {speaker.name} @ {native}Hz → {TARGET_SR}Hz")
        chunk_frames = max(160, int(TARGET_SR * 100 / 1000))
        residual = np.zeros(0, dtype=np.float32)
        self._last_recheck = time.time()

        try:
            while not self._stop_evt.is_set():
                try:
                    data = rec.record(numframes=block)
                except Exception as e:  # noqa: BLE001
                    self.status(f"录音中断: {e}")
                    break
                if data is None or len(data) == 0:
                    time.sleep(0.01)
                    continue
                mono = np.asarray(data, dtype=np.float32)
                if mono.ndim > 1:
                    mono = mono.mean(axis=1)
                mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)

                self._rms_ema = 0.8 * self._rms_ema + 0.2 * float(
                    np.sqrt(np.mean(mono * mono)) + 1e-12
                )
                if self.level_cb is not None:
                    now_lv = time.time()
                    if now_lv - self._last_level_at >= 0.1:  # 10Hz 足够，别把 UI 刷爆
                        self._last_level_at = now_lv
                        try:
                            self.level_cb(self._rms_ema)
                        except Exception:
                            pass

                pcm = resample(mono, native, TARGET_SR) if native != TARGET_SR else mono
                if residual.size:
                    pcm = np.concatenate((residual, pcm))
                pos = 0
                while pos + chunk_frames <= pcm.size:
                    for s in self._seg.push(pcm[pos : pos + chunk_frames]):
                        self.out.put((s, time.time()))
                    pos += chunk_frames
                # 不足一帧的尾巴留到下一轮，避免重采样后长度抖动导致丢帧
                residual = pcm[pos:].copy()

                # 当前设备一直没声音，就看看别处是不是换了路由
                now = time.time()
                if (
                    self.auto_select
                    and self.auto_switch
                    and now - self._last_recheck >= self.recheck_s
                    and self._rms_ema < self.probe_min_rms * 0.5
                ):
                    self._last_recheck = now
                    new_sp = self._find_other(sc, str(speaker.name))
                    if new_sp is not None:
                        try:
                            rec.__exit__(None, None, None)
                        except Exception:
                            pass
                        speaker = new_sp
                        rec, native, block = _open_loopback(sc, speaker)
                        residual = np.zeros(0, dtype=np.float32)
                        self._rms_ema = 0.0
                        self.active_name = str(speaker.name)
                        self.status(f"切换采集设备 → {speaker.name} @ {native}Hz")
        finally:
            try:
                rec.__exit__(None, None, None)
            except Exception:
                pass
            tail = self._seg.flush()
            if tail is not None and tail.size:
                self.out.put((tail, time.time()))
            self.status("采集已停止")
