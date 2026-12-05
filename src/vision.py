"""读屏解题：截一张屏，交给带视觉的模型，直接把答案写出来。

为什么单独一条链路：语音那一路只会「听」，笔试 / 手撕代码 / 行测图推都是视觉题，
不听也不说。这条链路和语音链路共用浮层和记录，所以面试里两种题能连着用。

模型：OpenAI 兼容的多模态接口。默认 `deepseek-flash`（input_modalities 含 image，实测可用），
换成任何吃 image_url 的模型都行——改 config.yaml 的 vision.model 即可。

隐私：截图落盘到 records/shots/，自便删；只往你配的那个 base_url 发。
"""
from __future__ import annotations

import base64
import ctypes
import io
import os
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Iterator

from . import config as C

DEFAULT_PROMPT = (
    "题目截图，直接作答：\n"
    "1. 先给结论——选择题只给选项字母，编程题给完整可运行代码，问答题给要点；\n"
    "2. 代码用 ``` 包起来并标注语言；\n"
    "3. 最后一行给不超过 30 字的理由或易错点；\n"
    "4. 简体中文，不复述题目。"
)


class VisionSolver:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        base = C.get_str(cfg, "vision.base_url", "").strip()
        self.base_url = base or C.get_str(cfg, "llm.base_url", "https://api.deepseek.com/v1")
        self.key_env = (
            C.get_str(cfg, "vision.api_key_env", "").strip()
            or C.get_str(cfg, "llm.api_key_env", "DEEPSEEK_API_KEY")
        )
        self.model = C.get_str(cfg, "vision.model", "deepseek-flash") or "deepseek-flash"
        self.max_side = max(320, C.get_int(cfg, "vision.max_side", 1280))
        self.quality = min(95, max(40, C.get_int(cfg, "vision.jpeg_quality", 80)))
        self.max_tokens = max(120, C.get_int(cfg, "vision.max_tokens", 2200))
        self.temperature = C.get_float(cfg, "vision.temperature", 0.2)
        # 思考强度：模型对着一张图会先「想」几千字再用掉额度，实测 minimal 比默认快一倍
        # 且能保证正文不被截断（默认强度下编程题会 1500 token 全花在思考上、正文为空）
        self.effort = (C.get_str(cfg, "vision.effort", "minimal") or "").strip()
        self.prompt = C.get_str(cfg, "vision.prompt", "") or DEFAULT_PROMPT
        self.shots_dir = Path(
            C.get_str(cfg, "records.dir", "") or (C.ROOT / "records")
        ) / "shots"
        self.capture_mode = (C.get_str(cfg, "vision.capture_mode", "all") or "all").strip().lower()
        self.keep_shots = max(0, C.get_int(cfg, "vision.keep_shots", 30))
        self.enabled = C.get_bool(cfg, "vision.enabled", True)
        self.last_ttft = 0.0
        self.last_cancelled = False
        self.last_shot: Path | None = None
        self._client = None
        self._api_key = ""

    # ---------------------------------------------------------- 可用性
    def available(self) -> tuple[bool, str]:
        if not self.enabled:
            return False, "读屏已在设置里关掉（vision.enabled）"
        key = C.env(self.key_env)
        if not key:
            return False, f"未配置 {self.key_env}，读屏不可用"
        try:
            import PIL  # noqa: F401
        except Exception:  # noqa: BLE001
            return False, "缺 Pillow，无法截图（pip install pillow）"
        return True, f"{self.model} · 截图上限 {self.max_side}px"

    def _ensure_client(self):
        if self._client is not None:
            return self._client
        from openai import OpenAI

        key = C.env(self.key_env)
        self._api_key = key
        try:
            import httpx

            C.clean_proxy_env()
            http = httpx.Client(
                timeout=httpx.Timeout(90.0, connect=8.0),
                limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=120.0),
            )
            self._client = OpenAI(base_url=self.base_url, api_key=key or "missing", http_client=http)
        except Exception:  # noqa: BLE001
            self._client = OpenAI(base_url=self.base_url, api_key=key or "missing")
        return self._client

    # ---------------------------------------------------------- 截图
    @staticmethod
    def _screen_bbox(mode: str) -> tuple[int, int, int, int] | None:
        """按模式求物理像素 bbox：all=None(全屏)，primary=主屏，cursor=鼠标所在屏。"""
        if mode not in ("primary", "cursor") or os.name != "nt":
            return None
        try:
            class _MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            u32 = ctypes.windll.user32
            pt = wintypes.POINT(0, 0)
            if mode == "cursor":
                u32.GetCursorPos(ctypes.byref(pt))
                hmon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            else:
                hmon = u32.MonitorFromPoint(pt, 1)  # MONITOR_DEFAULTTOPRIMARY
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if not hmon or not u32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                return None
            r = info.rcMonitor
            if r.right <= r.left or r.bottom <= r.top:
                return None
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
        except Exception:  # noqa: BLE001
            return None

    def _prune_shots(self) -> None:
        if self.keep_shots <= 0 or not self.shots_dir.exists():
            return
        try:
            files = sorted(self.shots_dir.glob("*.png"), key=lambda p: p.stat().st_mtime)
            excess = len(files) - self.keep_shots
            for old in files[: max(0, excess)]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except OSError:
            pass

    def capture(self, region: tuple[int, int, int, int] | None = None) -> tuple[Path | None, str]:
        """截屏（全屏 / 主屏 / 鼠标屏 / 指定区域），按 keep_shots 留档，返回 (路径, base64 JPEG)。"""
        from PIL import ImageGrab

        t0 = time.time()
        bbox = region if region is not None else self._screen_bbox(self.capture_mode)
        img = ImageGrab.grab(all_screens=True, bbox=bbox) if bbox else ImageGrab.grab(all_screens=True)
        if img.mode != "RGB":
            img = img.convert("RGB")

        path: Path | None = None
        if self.keep_shots > 0:
            self.shots_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = self.shots_dir / f"{stamp}.png"
            n = 2
            while path.exists():
                path = self.shots_dir / f"{stamp}-{n}.png"
                n += 1
            img.save(path, "PNG")
            self._prune_shots()

        small = img.copy()
        small.thumbnail((self.max_side, self.max_side))
        buf = io.BytesIO()
        small.save(buf, "JPEG", quality=self.quality, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        self.last_shot = path
        print(
            f"[vision] 截图 {img.width}×{img.height} → 上传 {small.width}×{small.height}"
            f" · {len(b64) // 1024} KB · {(time.time() - t0) * 1000:.0f}ms"
            f" · {path.name if path else '未留盘'}",
            flush=True,
        )
        return path, b64

    # ---------------------------------------------------------- 求解
    def _create(self, messages):
        """带 reasoning_effort 建流；模型不认这个参数就退回默认，只退一次。"""
        client = self._ensure_client()
        kw = dict(
            model=self.model,
            messages=messages,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            stream=True,
        )
        if self.effort:
            try:
                return client.chat.completions.create(**kw, reasoning_effort=self.effort)
            except TypeError:
                pass
            except Exception as e:  # noqa: BLE001
                msg = str(e)
                if "effort" not in msg.lower():
                    raise
                print(f"[vision] 该模型不认 reasoning_effort（{msg[:70]}），改用默认思考强度", flush=True)
            self.effort = ""
        return client.chat.completions.create(**kw)

    def stream(
        self,
        hint: str = "",
        region: tuple[int, int, int, int] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        ok, why = self.available()
        if not ok:
            raise RuntimeError(why)
        self.last_cancelled = False
        if cancel_event is not None and cancel_event.is_set():
            self.last_cancelled = True
            return
        _path, b64 = self.capture(region)
        if cancel_event is not None and cancel_event.is_set():
            self.last_cancelled = True
            return
        client = self._ensure_client()  # noqa: F841  (提前建好，截图时间不计入首字)

        ask = self.prompt
        if (hint or "").strip():
            ask += "\n\n补充说明（来自用户）：" + hint.strip()
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": ask},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                    },
                ],
            }
        ]

        t0 = time.time()
        self.last_ttft = 0.0
        emitted = False
        chars = 0
        truncated = False
        cancelled = False
        stream = self._create(messages)
        try:
            for chunk in stream:
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                if getattr(choices[0], "finish_reason", None) == "length":
                    truncated = True
                    continue
                delta = getattr(choices[0], "delta", None)
                piece = getattr(delta, "content", None) if delta is not None else None
                if not piece:
                    continue
                if not emitted:
                    self.last_ttft = time.time() - t0
                    emitted = True
                chars += len(piece)
                yield piece
        finally:
            if cancelled:
                close = getattr(stream, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001
                        pass

        self.last_cancelled = cancelled
        cost = time.time() - t0
        print(
            f"[vision] {cost:.2f}s · 首字 {self.last_ttft:.2f}s · {chars} 字"
            f" · effort={self.effort or 'default'}" + (" · 已停止" if cancelled else ""),
            flush=True,
        )
        if cancelled:
            return
        if not emitted:
            # 思考把额度吃光了：正文一个字都没有，得提示改配置，不能静默返回空白
            yield (
                "（这个模型把额度全用在思考上，正文被截断了。"
                "把 config.yaml 里 vision.max_tokens 调大，或让 vision.effort: minimal）"
            )
        elif truncated:
            yield "\n\n（到篇幅上限被截断，需要更长就把 vision.max_tokens 调大）"

    def answer(self, hint: str = "", region=None) -> str:
        return "".join(self.stream(hint, region)).strip()