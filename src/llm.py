"""答案生成：OpenAI 兼容的流式 chat completions。

两个刻意的设计（抄自 zt-interview 的实测经验）：

1. **前缀缓存纪律**：system 里只放整场面试不变的内容（人设 / 风格 / 简历 / JD），
   会随问题变化的面经检索结果压到最后一条 user 里。这样 system 前缀逐字节稳定，
   DeepSeek 的前缀缓存能命中简历那一大段，首字延迟明显下降。
2. **死连接只重试一次，且必须还没吐过字**：连接复用到被对端回收的 socket 时，
   重试一次用户无感；但如果已经流出了半段答案再重试，会把整段答案重复一遍。
"""
from __future__ import annotations

import collections
import threading
import time
from typing import Iterator

from . import config as C
from .profile import Profile

DEFAULT_SYSTEM = (
    "你是候选人的实时提词助手。根据对方的问题，用简体中文口语给出一段可以直接念出来的回答。"
    "问题来自语音识别，可能有错别字，先自行纠正再回答；不复述问题，不客套，直接给答案。"
)

STALE_HINTS = ("econnreset", "epipe", "socket hang up", "connection reset", "broken pipe")


def _is_stale_socket(err: BaseException) -> bool:
    text = f"{type(err).__name__} {err}".lower()
    return any(h in text for h in STALE_HINTS)


class AnswerEngine:
    def __init__(self, cfg: dict, profile: Profile | None = None) -> None:
        try:
            import httpx
        except ImportError:  # pragma: no cover
            httpx = None  # type: ignore[assignment]
        from openai import OpenAI

        self.base_url = C.get_str(cfg, "llm.base_url", "https://api.deepseek.com/v1")
        self.key_env = C.get_str(cfg, "llm.api_key_env", "DEEPSEEK_API_KEY")
        api_key = C.env(self.key_env)
        self.model = C.get_str(cfg, "llm.model", "deepseek-chat")
        self.temperature = C.get_float(cfg, "llm.temperature", 0.4)
        self.max_tokens = C.get_int(cfg, "llm.max_tokens", 360)
        self.system_prompt = C.get_str(cfg, "llm.system_prompt", DEFAULT_SYSTEM) or DEFAULT_SYSTEM
        turns = max(0, C.get_int(cfg, "llm.history_turns", 10))
        self._history: collections.deque[tuple[float, str, str]] = collections.deque(
            maxlen=max(2, turns * 2)
        )
        self.context_ttl = max(0.0, C.get_float(cfg, "llm.context_ttl_s", 300))
        self.profile = profile
        self.missing_key = not bool(api_key)

        kwargs = {}
        self._http = None
        if httpx is not None:  # 复用连接，避免每次答题都重新握手
            C.clean_proxy_env()
            kwargs["http_client"] = httpx.Client(
                timeout=httpx.Timeout(30.0, connect=8.0),
                limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=120.0),
            )
            self._http = kwargs["http_client"]
        self._client = OpenAI(base_url=self.base_url, api_key=api_key or "missing", **kwargs)
        self.last_ttft: float = 0.0
        self.last_cancelled: bool = False
        self._system = self._build_system()

    def reload_key(self, cfg: dict | None = None) -> bool:
        """界面上刚填的新 Key 要能立刻用：只重建客户端，历史上下文原样保留。"""
        from openai import OpenAI

        if cfg:
            self.base_url = C.get_str(cfg, "llm.base_url", self.base_url) or self.base_url
            self.model = C.get_str(cfg, "llm.model", self.model) or self.model
        key = C.env(self.key_env)
        self.missing_key = not bool(key)
        kwargs = {}
        try:
            import httpx

            old = getattr(self, "_http", None)
            if old is not None:
                try:
                    old.close()
                except Exception:  # noqa: BLE001
                    pass
            C.clean_proxy_env()
            kwargs["http_client"] = httpx.Client(
                timeout=httpx.Timeout(30.0, connect=8.0),
                limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=120.0),
            )
            self._http = kwargs["http_client"]
        except Exception:  # noqa: BLE001
            self._http = None
        self._client = OpenAI(base_url=self.base_url, api_key=key or "missing", **kwargs)
        return not self.missing_key

    # ---------------------------------------------------------- 提示词
    def _build_system(self) -> str:
        """整场面试不变的内容都放这里（前缀缓存命中区）。"""
        parts = [self.system_prompt.strip() or DEFAULT_SYSTEM]
        p = self.profile
        if p:
            if p.style.strip():
                parts.append("风格要求（优先于上面的字数要求）：\n" + p.style.strip())
            parts.append("候选人简历：\n" + (p.resume.strip() or "(未提供)"))
            parts.append("应聘岗位要求：\n" + (p.jd.strip() or "(未提供)"))
            if p.extra_context.strip():
                parts.append("额外背景：" + p.extra_context.strip())
        return "\n\n".join(x for x in parts if x)

    def reload_profile(self, profile: Profile) -> None:
        self.profile = profile
        self._system = self._build_system()

    # ---------------------------------------------------------- 上下文
    @property
    def turns(self) -> int:
        return sum(1 for _ts, role, _m in self._history if role == "user")

    @property
    def capacity(self) -> int:
        return (self._history.maxlen or 0) // 2

    def reset(self) -> int:
        n = self.turns
        self._history.clear()
        return n

    def _trim(self) -> None:
        if self.context_ttl:
            now = time.time()
            while self._history and now - self._history[0][0] > self.context_ttl:
                self._history.popleft()
        while self._history and self._history[0][1] != "user":
            self._history.popleft()

    def notes_for(self, question: str) -> str:
        """面经检索（动态内容，放最后一条 user）。"""
        p = self.profile
        if not p or not p.notes:
            return ""
        try:
            return p.notes.search(question)
        except Exception:  # noqa: BLE001
            return ""

    def build_messages(self, question: str, notes: str) -> list[dict]:
        msgs: list[dict] = [{"role": "system", "content": self._system}]
        msgs.extend({"role": role, "content": text} for _ts, role, text in self._history)
        tail: list[str] = []
        if notes:
            n = self.profile.notes_count() if self.profile else 0
            docs = len(self.profile.notes.docs()) if self.profile and self.profile.notes else 0
            tail.append(
                f"【面经参考】下面是候选人的 {n} 条面经要点（来自 {docs} 份资料）里与本题最相关的几条，"
                "仅供参考：只挑最贴题的 1~2 条要点融进自己的话，别照抄、别分点罗列，"
                "与简历冲突时以简历为准：\n" + notes
            )
        tail.append("面试官问：" + question.strip())
        if notes:
            # 最后一行再压一次长度：塞了面经以后模型容易照着条目铺开，实测会超到 220+
            tail.append("（口语作答，180 字以内说完，不分点、不复述问题）")
        msgs.append({"role": "user", "content": "\n\n".join(tail)})
        return msgs

    # ---------------------------------------------------------- 生成
    def stream(
        self,
        question: str,
        cancel_event: threading.Event | None = None,
    ) -> Iterator[str]:
        self._trim()
        notes = self.notes_for(question)
        messages = self.build_messages(question, notes)

        parts: list[str] = []
        emitted = False
        cancelled = False
        attempt = 0
        t0 = time.time()
        self.last_ttft = 0.0
        self.last_cancelled = False

        while True:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            stream = None
            try:
                stream = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                    stream=True,
                )
                for chunk in stream:
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        break
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    piece = getattr(delta, "content", None) if delta is not None else None
                    if not piece:
                        continue
                    if not emitted:
                        self.last_ttft = time.time() - t0
                        emitted = True
                    parts.append(piece)
                    yield piece
                break
            except Exception as e:  # noqa: BLE001
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                # 已经吐过字就别重试：重试会把整段答案再说一遍
                if attempt == 0 and not emitted and _is_stale_socket(e):
                    attempt += 1
                    print("[llm] 连接复用失败，重建后重试一次", flush=True)
                    continue
                raise
            finally:
                if cancelled and stream is not None:
                    close = getattr(stream, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:  # noqa: BLE001
                            pass

        self.last_cancelled = cancelled
        if cancelled:
            return
        answer = "".join(parts).strip()
        if answer:
            now = time.time()
            # 只存纯问题：面经块是当轮检索出来的临时材料，留在历史里会污染上下文、
            # 还会让每轮多背 1200 字，前缀缓存跟着失效。
            self._history.append((now, "user", "面试官问：" + question.strip()))
            self._history.append((now, "assistant", answer))

    def answer(self, question: str) -> str:
        return "".join(self.stream(question)).strip()