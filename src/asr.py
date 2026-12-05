"""语音识别后端：本地 faster-whisper 或 OpenAI 兼容接口。"""
from __future__ import annotations

import io
import os
import threading
import re
import time
import wave
from difflib import SequenceMatcher
from typing import Protocol

import numpy as np

from . import config as C

# --- 国内镜像兜底：不设就会直连 huggingface.co，几十 KB/s 甚至超时 ---
# 用户自己在系统环境变量里设了就以他为准（setdefault）
HF_MIRROR_APPLIED = True
for _k, _v in (
    ("HF_ENDPOINT", "https://hf-mirror.com"),
    ("HF_HUB_DISABLE_XET", "1"),            # Xet 通道在国内常 401
    ("HF_HUB_DISABLE_SYMLINKS_WARNING", "1"),
    ("HF_HUB_ETAG_TIMEOUT", "30"),
    ("HF_HUB_DOWNLOAD_TIMEOUT", "60"),
):
    os.environ.setdefault(_k, _v)


class ASR(Protocol):
    name: str

    def transcribe(self, samples: np.ndarray) -> str: ...


def to_wav_bytes(samples: np.ndarray, samplerate: int = 16000) -> bytes:
    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2", copy=False)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(samplerate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _cuda_usable() -> tuple[bool, str]:
    """探测 CUDA 是否真的能用：光有驱动不行，cuBLAS 的 DLL 必须能加载。"""
    try:
        import ctranslate2  # type: ignore

        if ctranslate2.get_cuda_device_count() <= 0:
            return False, "没有 CUDA 设备"
    except Exception as e:  # noqa: BLE001
        return False, f"ctranslate2 不可用: {e}"
    try:
        import ctypes

        for dll in ("cublas64_12.dll", "cublas64_11.dll"):
            try:
                ctypes.WinDLL(dll)
                return True, "ok"
            except OSError:
                continue
        return False, "缺少 cublas64_12.dll（未安装 CUDA runtime）"
    except Exception as e:  # noqa: BLE001
        return False, f"DLL 探测失败: {e}"


# 技术面试常见术语。whisper 中文最容易栽在同音字上（自注意力→自助益力、
# RAG→Rack、延迟高→颜值高、兜底→都抵），把词表塞进 initial_prompt 能直接纠正，
# 实测错字从 23 降到 1。按自己岗位改 config.yaml 的 asr.local.hotwords 即可。
DEFAULT_HOTWORDS = [
    "Transformer", "自注意力机制", "多头注意力", "大模型", "RAG", "检索", "重排",
    "向量库", "embedding", "微调", "LoRA", "提示词工程", "推理延迟", "吞吐", "量化",
    "蒸馏", "显存", "并发", "兜底", "幻觉", "评测", "召回率", "准确率", "幻觉率",
]


def _compose_prompt(base: str, hotwords: list[str]) -> str:
    parts: list[str] = []
    if base and base.strip():
        parts.append(base.strip())
    for w in hotwords or []:
        w = (w or "").strip()
        if w and w not in parts:
            parts.append(w)
    return " ".join(parts)


class LocalASR:
    """faster-whisper。首次运行会自动下载模型权重（国内建议设 HF_ENDPOINT 镜像）。"""

    def __init__(self, cfg: dict) -> None:
        self.model_name = C.get_str(cfg, "asr.local.model", "small")
        self.device = C.get_str(cfg, "asr.local.device", "auto")
        self.compute_type = C.get_str(cfg, "asr.local.compute_type", "int8")
        self.language = C.get_str(cfg, "asr.local.language", "zh") or None
        self.beam_size = C.get_int(cfg, "asr.local.beam_size", 3)
        # 热词表 → initial_prompt。实测（build/try_hotword.py，8 条 AI 岗真题）：
        # 空提示 23 个同音错字，只塞词表 1 个，整句提示 2 个且更容易被「念」出来。
        # 所以默认只拼短词表，静音段由 no_speech_threshold + guard_echo 兜住。
        self.initial_prompt = _compose_prompt(
            C.get_str(cfg, "asr.local.initial_prompt", ""),
            C.get_list(cfg, "asr.local.hotwords", DEFAULT_HOTWORDS),
        )
        self.hotwords = C.get_list(cfg, "asr.local.hotwords", DEFAULT_HOTWORDS)
        self.repair_homophones = C.get_bool(cfg, "asr.local.repair_homophones", True)
        self.no_speech_threshold = C.get_float(cfg, "asr.local.no_speech_threshold", 0.55)
        self.simplify = C.get_bool(cfg, "asr.local.simplify", True)
        self.download_root = C.get_str(cfg, "asr.local.download_root", "") or None
        self.name = f"local:{self.model_name}"

        if self.device in ("auto", "cuda"):
            ok, why = _cuda_usable()
            if ok:
                self.device = "cuda"
                if self.compute_type == "int8":
                    self.compute_type = "int8_float16"
            else:
                if self.device == "cuda":
                    print(f"[asr] 指定了 cuda 但不可用（{why}），回退 CPU", flush=True)
                self.device = "cpu"
                if self.compute_type in ("float16", "int8_float16"):
                    self.compute_type = "int8"

        self._model = self._load(self.device, self.compute_type)
        self.name = f"local:{self.model_name}@{self.device}/{self.compute_type}"

    def _load(self, device: str, compute_type: str):
        from faster_whisper import WhisperModel

        try:
            return WhisperModel(
                self.model_name,
                device=device,
                compute_type=compute_type,
                download_root=self.download_root,
            )
        except Exception as e:  # noqa: BLE001
            if device != "cpu":
                print(f"[asr] {device} 加载失败（{e}），改用 CPU", flush=True)
                self.device, self.compute_type = "cpu", "int8"
                return WhisperModel(
                    self.model_name,
                    device="cpu",
                    compute_type="int8",
                    download_root=self.download_root,
                )
            raise RuntimeError(
                "加载 whisper 模型失败，按顺序排查：\n"
                "  1) 首次运行要联网下载权重；国内先设  set HF_ENDPOINT=https://hf-mirror.com\n"
                "     并加  set HF_HUB_DISABLE_XET=1  （否则 Xet 通道 401）\n"
                "  2) 缓存已损坏；删掉 ~/.cache/huggingface/hub/models--Systran--faster-whisper-* 后重试\n"
                "  3) 设备/精度不匹配；CPU 用 compute_type: int8，GPU 用 float16\n"
                f"  原始错误: {type(e).__name__}: {e}"
            ) from e

    def transcribe(self, samples: np.ndarray) -> str:
        if samples.size < 1600:
            return ""
        try:
            text = self._transcribe(samples)
        except RuntimeError as e:
            msg = str(e).lower()
            if self.device != "cpu" and ("cublas" in msg or "cudnn" in msg or "cuda" in msg):
                print(f"[asr] CUDA 推理失败（{e}），切 CPU 重试", flush=True)
                self._model = self._load("cpu", "int8")
                text = self._transcribe(samples)
            else:
                raise
        if self.simplify:
            text = to_simplified(text)
        return self._polish(text)

    def _polish(self, text: str) -> str:
        """繁→简之后的最后一道：同音术语回写（都底→兜底）。"""
        if not self.repair_homophones:
            return text
        fixed, fixes = repair_terms(text, self.hotwords)
        if fixes:
            desc = "、".join(f"{a}→{b}" for a, b in fixes)
            print(f"[asr] 同音纠正：{desc}", flush=True)
        return fixed

    def _transcribe(self, samples: np.ndarray) -> str:
        kwargs = {}
        if self.initial_prompt:
            kwargs["initial_prompt"] = self.initial_prompt
        segments, _info = self._model.transcribe(
            samples.astype(np.float32, copy=False),
            language=self.language,
            beam_size=self.beam_size,
            vad_filter=False,
            condition_on_previous_text=False,
            without_timestamps=True,
            # 静音/噪声段直接判成空，别让模型自由发挥
            no_speech_threshold=self.no_speech_threshold,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            **kwargs,
        )
        return guard_echo("".join(getattr(s, "text", "") for s in segments).strip(), self.initial_prompt)


def to_simplified(text: str) -> str:
    """繁体转简体。whisper 对短句偶尔吐繁体，这里统一收成简体。"""
    if not text:
        return text
    try:
        from zhconv import convert  # 纯 Python，装不上也不影响主流程

        return convert(text, "zh-cn")
    except Exception:
        return text


_PINYIN_CACHE: dict[tuple[str, ...], dict[tuple[str, ...], str]] = {}


def _hotword_pinyin(hotwords: list[str]) -> dict[tuple[str, ...], str]:
    key = tuple(hotwords)
    if key in _PINYIN_CACHE:
        return _PINYIN_CACHE[key]
    table: dict[tuple[str, ...], str] = {}
    try:
        from pypinyin import lazy_pinyin  # 纯 Python，几百 KB

        for w in hotwords:
            w = (w or "").strip()
            if len(w) >= 2 and all("\u4e00" <= ch <= "\u9fff" for ch in w):
                table[tuple(lazy_pinyin(w))] = w
    except Exception:
        table = {}
    _PINYIN_CACHE[key] = table
    return table


def repair_terms(text: str, hotwords: list[str]) -> tuple[str, list[tuple[str, str]]]:
    """把「同音不同字」的术语改回来：都底→兜底、自助益力→自注意力机制。

    只在拼音序列完全相同、长度相同、汉字不同时才改；声母不同的（延迟高→颜值高）不动，
    判不准就留着——反正答题模型自己也会按语义纠正。返回 (新文本, 改动列表)。
    """
    if not text or not hotwords:
        return text, []
    table = _hotword_pinyin(hotwords)
    if not table:
        return text, []
    try:
        from pypinyin import lazy_pinyin
    except Exception:
        return text, []

    correct = set(table.values())
    sizes = sorted({len(k) for k in table}, reverse=True)
    out = list(text)
    fixes: list[tuple[str, str]] = []
    for size in sizes:
        i = 0
        while i + size <= len(out):
            chunk = "".join(out[i : i + size])
            if chunk not in correct:
                hit = table.get(tuple(lazy_pinyin(chunk)))
                if hit and hit != chunk:
                    fixes.append((chunk, hit))
                    out[i : i + size] = list(hit)
            i += 1
    return "".join(out), fixes


def _similar(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def guard_echo(text: str, prompt: str) -> str:
    """whisper 在静音段可能把 initial_prompt 本身吐出来，这里挡掉。"""
    t = (text or "").strip()
    p = (prompt or "").strip()
    if not t:
        return ""
    if p and (t in p or p in t or _similar(t, p) > 0.72):
        print(f"[asr] 提示词回声，丢弃: {t!r}", flush=True)
        return ""
    # 纯标点/单字这种也别往下传
    if len(t.strip("。，、？！.,?!…—- ")) < 2:
        print(f"[asr] 太短，丢弃: {t!r}", flush=True)
        return ""
    return t


# ---------------------------------------------------------------- 云端识别
#
# 客户反馈"识别不准"多数不是模型太小，而是 whisper-small 对中文口语 + 专业术语
# + 会议室混响的组合本来就吃力。换云端两个直接收益：模型大得多、且不用本机算力。
#
# 默认走 OpenAI 的转写模型（`POST /v1/audio/transcriptions`，返回 {"text": "…"}），
# 因为它在中文口语上比 whisper-small 强一大截，而且吃 prompt —— 热词表能直接喂进去。
# base_url 可以在界面上改：走中转站/自建网关的人填自己的地址就行，key 一栏照填。
#
# 下面这些预设只是「填好的默认值」，界面上的三个输入框随时能覆盖任何一项。
def _log(msg: str) -> None:
    """控制台是 GBK 时，print 遇到 ¥/emoji 会抛 UnicodeEncodeError —— 日志不能反咬业务。"""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("gbk", "replace").decode("gbk"), flush=True)
    except Exception:  # noqa: BLE001
        pass


CLOUD_MODELS = (
    "gpt-4o-mini-transcribe",
    "gpt-4o-transcribe",
    "whisper-1",
    # 百炼（阿里云）：这个不是 /audio/transcriptions，是 chat/completions + input_audio，
    # 见下面 _CHAT_RE / CloudASR._transcribe_chat
    "qwen3-asr-flash",
)

# 哪些模型走「chat + input_audio」通道。OpenAI 的 whisper / 4o-transcribe 走
# /audio/transcriptions（multipart），而 Qwen-ASR 系列在百炼上只有 chat/completions
# 这一条路（实测 /audio/transcriptions 返回 404）。
_CHAT_RE = re.compile(r"asr-flash|qwen[\w.]*-asr", re.I)

PRESETS: dict[str, dict] = {
    # 百炼（DashScope）OpenAI 兼容端点。注意它不是 /audio/transcriptions，
    # 而是 chat/completions + input_audio，所以预设里带 api: chat。
    "dashscope": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen3-asr-flash",
        "key_env": "DASHSCOPE_API_KEY",
        "minimal_params": False,
        "api": "chat",
    },
    "openai": {
        "base_url": "https://api.openai.com/v1",
        # 4o-mini-transcribe 在中文口语上明显强于 whisper-1，价格还低；想更准换 gpt-4o-transcribe
        "model": "gpt-4o-mini-transcribe",
        "key_env": "OPENAI_API_KEY",
        # 官方端点吃 language / prompt / response_format，热词和简体化都靠它们
        "minimal_params": False,
    },
    "siliconflow": {
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "FunAudioLLM/SenseVoiceSmall",
        "key_env": "SILICONFLOW_API_KEY",
        # 这个端点只声明了 file + model，多塞 language/prompt/response_format 会被 400
        "minimal_params": True,
    },
    "custom": {
        "base_url": "",
        "model": "",
        "key_env": "ASR_API_KEY",
        "minimal_params": True,
    },
}


def _cloud_cfg(cfg: dict) -> dict:
    """把 asr.cloud.* 与预设合并：显式配置 > 预设 > 兜底。"""
    preset_name = (C.get_str(cfg, "asr.cloud.preset", "openai") or "openai").lower()
    preset = dict(PRESETS.get(preset_name, PRESETS["openai"]))
    base = C.get_str(cfg, "asr.cloud.base_url", "") or preset.get("base_url", "")
    model = C.get_str(cfg, "asr.cloud.model", "") or preset.get("model", "")
    key_env = C.get_str(cfg, "asr.cloud.api_key_env", "") or preset.get("key_env", "")
    minimal = C.get_bool(cfg, "asr.cloud.minimal_params", bool(preset.get("minimal_params", True)))
    return {
        "preset": preset_name,
        "base_url": base.rstrip("/"),
        "model": model,
        "key_env": key_env,
        "minimal_params": minimal,
        "api_key": C.env(key_env) if key_env else "",
        "language": C.get_str(cfg, "asr.local.language", "zh") or None,
        "timeout_s": max(3, C.get_int(cfg, "asr.cloud.timeout_s", 8)),
        "retries": max(0, C.get_int(cfg, "asr.cloud.retries", 1)),
        # api: chat=百炼那种 chat+input_audio；transcribe=OpenAI 的 /audio/transcriptions；
        # auto=按模型名判断（qwen*-asr / *asr-flash 走 chat）
        "api": (C.get_str(cfg, "asr.cloud.api", "") or preset.get("api", "auto")).lower(),
        "prompt": C.get_str(cfg, "asr.cloud.prompt", ""),
        "price_per_second": C.get_float(cfg, "asr.cloud.price_per_second", 0.00022),
    }


_TAG_RE = re.compile(r"<\|[^|]*\|>")


def _clean_cloud(text: object) -> str:
    """有些部署会返回 <|zh|><|NEUTRAL|><|Speech|> 这类标记，去掉再往下走。"""
    t = str(text or "")
    t = _TAG_RE.sub("", t)
    return " ".join(t.split())


def _is_connect_error(e: BaseException) -> bool:
    """网络层失败（连不上、DNS、代理、TLS、读超时）区别于 401/429 这类业务失败。"""
    name = type(e).__name__
    if any(t in name for t in ("Connect", "Timeout", "Unreachable", "ProxyError")):
        return True
    text = str(e)[:200]
    return any(
        t in text
        for t in ("Connection refused", "timed out", "getaddrinfo", "SSL", "Proxy", "Name or service")
    )


class CloudASR:
    """OpenAI 兼容的 /audio/transcriptions。

    base_url / model 可以填任何兼容网关（国内中转、自建 one-api、官方 OpenAI…）。
    网关不认 language/response_format/prompt 时，会自动退回「只发 file+model」。
    """

    def __init__(self, cfg: dict) -> None:
        self.c = _cloud_cfg(cfg)
        self.hotwords = C.get_list(cfg, "asr.local.hotwords", DEFAULT_HOTWORDS)
        self.simplify = C.get_bool(cfg, "asr.local.simplify", True)
        self.repair_homophones = C.get_bool(cfg, "asr.local.repair_homophones", True)
        self.initial_prompt = _compose_prompt(
            C.get_str(cfg, "asr.local.initial_prompt", "" ), self.hotwords
        )
        self.last_ms = 0
        self.last_seconds = 0.0
        self.last_cost = 0.0
        self._client = None
        # 网关教育过我们一次之后，就不再发可选参数（省一次 400 往返）
        self.minimal_auto = bool(self.c["minimal_params"])
        # 两条通道：OpenAI 的 /audio/transcriptions（multipart），或百炼的 chat+input_audio
        api = self.c.get("api") or "auto"
        self.chat_mode = api == "chat" or (
            api == "auto" and bool(_CHAT_RE.search(self.c["model"] or ""))
        )
        self.name = f"cloud:{self.c['preset']}/{self.c['model']}" + ("·chat" if self.chat_mode else "")

    # -- 可用性 -------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        if not self.c["base_url"]:
            return False, "没填 base_url"
        if not self.c["api_key"]:
            return False, f"缺 {self.c['key_env']}"
        return True, f"{self.c['preset']}/{self.c['model']}"

    def _ensure(self):
        if self._client is None:
            import httpx

            C.clean_proxy_env()
            self._client = httpx.Client(
                timeout=httpx.Timeout(self.c["timeout_s"], connect=min(4.0, self.c["timeout_s"])),
                headers={"Authorization": f"Bearer {self.c['api_key']}"},
            )
        return self._client

    def transcribe(self, samples: np.ndarray) -> str:
        if samples.size < 1600:
            return ""
        ok, why = self.available()
        if not ok:
            raise RuntimeError(f"云端识别不可用：{why}")

        prompt_sent = (
            self.c["prompt"] if self.chat_mode else ("" if self.minimal_auto else self.initial_prompt)
        )
        raw = self._transcribe_chat(samples) if self.chat_mode else self._transcribe_file(samples)

        text = _clean_cloud(raw)
        text = guard_echo(text, prompt_sent)
        if self.simplify:
            text = to_simplified(text)
        if self.repair_homophones:
            text, fixes = repair_terms(text, self.hotwords)
            if fixes:
                print("[asr] 同音纠正：" + "、".join(f"{a}→{b}" for a, b in fixes), flush=True)
        return text

    # -- 通道一：OpenAI 的 /audio/transcriptions（multipart）------------------
    def _transcribe_file(self, samples: np.ndarray) -> str:
        wav = to_wav_bytes(samples, 16000)

        def _body(minimal: bool) -> dict:
            data = {"model": self.c["model"]}
            if not minimal:
                data["response_format"] = "json"
                if self.c["language"]:
                    data["language"] = self.c["language"]
                if self.initial_prompt:
                    data["prompt"] = self.initial_prompt
            return data

        url = f"{self.c['base_url']}/audio/transcriptions"
        last: Exception | None = None
        for attempt in range(self.c["retries"] + 1):
            try:
                t0 = time.time()
                r = self._ensure().post(
                    url,
                    data=_body(self.minimal_auto),
                    files={"file": ("segment.wav", wav, "audio/wav")},
                )
                self.last_ms = int((time.time() - t0) * 1000)
                if r.status_code == 404:
                    raise RuntimeError(
                        "HTTP 404：这个地址没有 /audio/transcriptions。百炼（DashScope）的 "
                        "qwen3-asr-flash 要走 chat 通道——把 asr.cloud.api 设成 chat"
                        "（或直接用预设 dashscope）；OpenAI 官方和多数中转站才用这个接口。"
                    )
                if r.status_code >= 400:
                    # 400/422 多半是网关不认 response_format / language / prompt。
                    # 自己降一级再试一次，别让用户改配置。
                    if r.status_code in (400, 422) and not self.minimal_auto:
                        self.minimal_auto = True
                        print(
                            f"[asr] 网关（{self.c['base_url']}）不接受可选参数，"
                            f"已自动改成只发 file+model 再试：{r.text[:120]}",
                            flush=True,
                        )
                        r = self._ensure().post(
                            url,
                            data=_body(True),
                            files={"file": ("segment.wav", wav, "audio/wav")},
                        )
                        self.last_ms = int((time.time() - t0) * 1000)
                        if r.status_code >= 400:
                            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
                    else:
                        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
                payload = r.json()
                text = payload.get("text", "") if isinstance(payload, dict) else str(payload)
                return text
            except Exception as e:  # noqa: BLE001
                last = e
                self._client = None
                # 连不上/超时重试只会把 4.5s 拖成 9s，直接抛给上层走本地兜底
                # （注意必须是 raise，不能 break —— break 会让 text 未定义）
                if _is_connect_error(e):
                    raise
                if attempt < self.c["retries"]:
                    time.sleep(0.25 * (attempt + 1))
        raise RuntimeError(f"云端识别失败：{type(last).__name__}: {last}") from last

    # -- 通道二：百炼 chat + input_audio（qwen3-asr-flash 只认这条）----------
    def _transcribe_chat(self, samples: np.ndarray) -> str:
        import base64

        wav = to_wav_bytes(samples, 16000)
        b64 = base64.b64encode(wav).decode()
        content: list[dict] = []
        if self.c["prompt"]:
            content.append({"type": "text", "text": self.c["prompt"]})
        content.append(
            {"type": "input_audio", "input_audio": {"data": f"data:audio/wav;base64,{b64}"}}
        )
        payload = {"model": self.c["model"], "messages": [{"role": "user", "content": content}]}
        url = f"{self.c['base_url']}/chat/completions"

        last: Exception | None = None
        for attempt in range(self.c["retries"] + 1):
            try:
                t0 = time.time()
                r = self._ensure().post(url, json=payload)
                self.last_ms = int((time.time() - t0) * 1000)
                if r.status_code >= 400:
                    hint = (
                        "（chat 通道：确认模型名是 qwen3-asr-flash、地址是 …/compatible-mode/v1）"
                        if r.status_code in (400, 404)
                        else ""
                    )
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}{hint}")
                body = r.json()
                usage = body.get("usage") or {}
                secs = float(usage.get("seconds") or (samples.size / 16000.0))
                self.last_seconds = round(secs, 2)
                self.last_cost = round(secs * float(self.c["price_per_second"]), 5)
                msg = (body.get("choices") or [{}])[0].get("message") or {}
                _log(
                    f"[asr] 云端 {self.last_ms / 1000:.2f}s · {secs:.1f}s 音频 {self.last_cost:.4f} 元"
                )
                return msg.get("content", "")
            except Exception as e:  # noqa: BLE001
                last = e
                self._client = None
                if _is_connect_error(e):
                    raise
                if attempt < self.c["retries"]:
                    time.sleep(0.25 * (attempt + 1))
        raise RuntimeError(f"云端识别失败：{type(last).__name__}: {last}") from last

# 老名字保留，别让老配置 / 老脚本一夜之间报错
OpenAIASR = CloudASR


_LOCAL_LOCK = threading.Lock()
_LOCAL_CACHE: dict[str, "LocalASR"] = {}


def _local_key(cfg: dict) -> str:
    return "|".join(
        (
            C.get_str(cfg, "asr.local.model", "small"),
            C.get_str(cfg, "asr.local.device", "auto"),
            C.get_str(cfg, "asr.local.compute_type", "int8"),
        )
    )


def shared_local(cfg: dict, quiet: bool = False) -> "LocalASR":
    """本地模型全局只加载一份：预热和兜底共用，避免重复吃 500MB。"""
    key = _local_key(cfg)
    with _LOCAL_LOCK:
        got = _LOCAL_CACHE.get(key)
        if got is None:
            if not quiet:
                print("[asr] 正在加载本地模型作为兜底…", flush=True)
            got = LocalASR(cfg)
            _LOCAL_CACHE[key] = got
        return got


def preload_local(cfg: dict) -> bool:
    """后台把本地模型加载好。已经加载过就返回 False（不用再起线程）。"""
    if _local_key(cfg) in _LOCAL_CACHE:
        return False

    def _work() -> None:
        t0 = time.perf_counter()
        try:
            shared_local(cfg, quiet=True)
            print(
                f"[asr] 本地兜底已预热（{time.perf_counter() - t0:.1f}s），"
                f"云端万一连不上可以秒切",
                flush=True,
            )
        except Exception as e:  # noqa: BLE001
            print(f"[asr] 预热本地模型失败：{type(e).__name__}: {e}", flush=True)

    threading.Thread(target=_work, name="asr-preload", daemon=True).start()
    return True


class FallbackASR:
    """云端优先，失败就本段改用本地模型，并静默一段时间避免反复超时。"""

    def __init__(self, cfg: dict, cooldown_s: int = 60) -> None:
        self.cfg = cfg
        self.cooldown_s = cooldown_s
        self.cloud = CloudASR(cfg)
        self.local = None
        self.down_until = 0.0
        self.fell_back = 0
        ok, why = self.cloud.available()
        self.name = (
            f"cloud:{self.cloud.c['model']}" if ok else f"cloud(缺 key:{why})"
        )
        if ok and C.get_bool(cfg, "asr.preload_local_fallback", True):
            preload_local(cfg)

    def _local(self, quiet: bool = False) -> "LocalASR":
        got = shared_local(self.cfg, quiet=quiet)
        self.local = got
        return got

    def transcribe(self, samples: np.ndarray) -> str:
        now = time.time()
        if now >= self.down_until:
            try:
                return self.cloud.transcribe(samples)
            except Exception as e:  # noqa: BLE001
                self.fell_back += 1
                cool = 600 if _is_connect_error(e) else self.cooldown_s
                self.down_until = now + cool
                if _is_connect_error(e):
                    print(
                        f"[asr] 云端连不上（{type(e).__name__}），本次面试改用本地识别。"
                        f"国内直连 {self.cloud.c['base_url']} 常超时，检查网络/代理，"
                        f"或在设置里把 Base URL 换成中转地址后再点「测一下」",
                        flush=True,
                    )
                else:
                    print(
                        f"[asr] 云端失败（{type(e).__name__}: {e}），"
                        f"这一段改用本地，接下来 {cool}s 直接走本地",
                        flush=True,
                    )
        return self._local().transcribe(samples)


def key_env_of(cfg: dict) -> str:
    """当前云端预设用的环境变量名 —— 界面要拿它显示「已配置 sk-…3dca」。"""
    return _cloud_cfg(cfg)["key_env"]


def resolve_provider(cfg: dict) -> str:
    """auto 的判定：云端 key 在就用云端，否则本地。"""
    p = (C.get_str(cfg, "asr.provider", "auto") or "auto").lower()
    if p in ("local", "cloud"):
        return p
    if p == "openai":
        return "cloud"
    return "cloud" if CloudASR(cfg).available()[0] else "local"


def env_hint(cfg: dict) -> tuple[str, str]:
    """(打码后的 Key, 来源)。来源为空表示没配。

    界面拿它写 placeholder：有值就说明「环境里已经有了，不用再填」。
    """
    c = _cloud_cfg(cfg)
    key = c["api_key"]
    if not key:
        return "", ""
    return C.mask_key(key), C.env_origin(c["key_env"])


def describe(cfg: dict) -> tuple[str, bool, str]:
    """给界面「开播检查」用：说清楚现在到底走哪条路。"""
    p = resolve_provider(cfg)
    if p == "cloud":
        c = _cloud_cfg(cfg)
        ok, why = CloudASR(cfg).available()
        if not ok:
            fb = C.get_bool(cfg, "asr.fallback_to_local", True)
            return (
                f"云端未就绪（{why}），" + ("已自动用本地" if fb else "识别会失败"),
                False,
                "去配",
            )
        label = "云端 · " + (c["model"] or c["preset"]).split("/")[-1]
        if c["base_url"] and "api.openai.com" not in c["base_url"]:
            host = c["base_url"].split("//")[-1].split("/")[0]
            label += f" @ {host}"
        notes: list[str] = []
        if CloudASR(cfg).chat_mode:
            notes.append("chat 通道")
        origin = C.env_origin(c["key_env"])
        if origin:
            notes.append(f"Key 来自{origin}")
        if C.get_bool(cfg, "asr.cloud.fallback", True) or C.get_bool(
            cfg, "asr.fallback_to_local", True
        ):
            notes.append("失败转本地")
        if notes:
            label += "（" + "，".join(notes) + "）"
        return label, True, ""
    m = C.get_str(cfg, "asr.local.model", "small")
    return f"本地 · {m} · 离线", True, ""


def build_asr(cfg: dict) -> ASR:
    p = resolve_provider(cfg)
    fallback = C.get_bool(cfg, "asr.fallback_to_local", True)
    if p == "cloud":
        if fallback:
            return FallbackASR(cfg)
        return CloudASR(cfg)
    return LocalASR(cfg)
