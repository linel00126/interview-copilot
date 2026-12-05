"""采集 → 识别 → 生成 的流水线。

一个线程串行处理「语音段」和「手动请求」（输入框 / 重答第 N 条 / 答最新一条），
这样不会出现两条答案同时往浮层里流。
"""
from __future__ import annotations

import collections
import os
import queue
import threading
import time
import traceback

import numpy as np

from . import config as C
from .asr import build_asr
from .llm import AnswerEngine
from .profile import Profile
from .records import Recorder


def hint_for(err: BaseException) -> str:
    """把 LLM 抛的异常翻成一句能操作的话（浮层要给人看，不是给日志看）。"""
    text = f"{type(err).__name__}: {err}"
    low = text.lower()
    if "authentication" in low or "401" in low or "invalid api key" in low:
        return "API Key 无效或未配置，检查环境变量后重启本程序"
    if "insufficient" in low or "402" in low or "balance" in low or "quota" in low:
        return "账户余额/额度不足，充值后再试"
    if "403" in low:
        return "Key 没有该模型权限，或地区受限"
    if "429" in low or "rate limit" in low:
        return "请求太频繁被限流，等几秒按重答"
    if "timeout" in low or "timed out" in low:
        return "网络超时，检查代理/网络后按重答"
    if "connect" in low or "dns" in low or "getaddrinfo" in low:
        return "连不上接口，检查网络或 base_url"
    if "model" in low and "not found" in low:
        return "模型名不存在，检查 llm.model"
    if "length" in low or "context" in low:
        return "上下文太长被截断，按 Ctrl+Alt+R 清上文"
    return text[:160]


# 半句被切成两段时的典型开头（「也就是说……」「然后……」「而且……」）
_CONT_STRONG = (
    "也就是说", "就是说", "换句话说", "也就是说", "然后", "而且", "另外", "其实",
    "所以", "因此", "但是", "不过", "因为", "还有", "再者", "接着", "同时",
)
_CONT_HEAD = _CONT_STRONG + ("就是", "那么", "这", "那", "它", "他", "我", "你", "对", "嗯", "呃")


def _needs_space(a: str, b: str) -> bool:
    """中文直接粘，英文/数字之间留一个空格。"""
    if not a or not b:
        return False
    return a[-1].isascii() and a[-1].isalnum() and b[0].isascii() and b[0].isalnum()


class Worker(threading.Thread):
    def __init__(
        self,
        cfg: dict,
        seg_queue: "queue.Queue[np.ndarray]",
        overlay,
        profile: Profile | None = None,
        recorder: Recorder | None = None,
        context: str = "",
    ) -> None:
        super().__init__(daemon=True, name="answer-worker")
        self.cfg = cfg
        self.q = seg_queue
        self.ui = overlay
        self.profile = profile
        self.recorder = recorder
        self.context = context
        self._stop = threading.Event()
        self._cancel_gen = threading.Event()
        self._generating = threading.Event()
        self._asr_ready = threading.Event()
        self._asr_lock = threading.Lock()
        self._asr_busy = threading.Event()
        self._asr_inflight_ts = 0.0
        self._ready_q: "queue.Queue[tuple[np.ndarray, str, float]]" = queue.Queue()
        self._asr_thread: threading.Thread | None = None
        self._actions: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.asr = None
        self.engine: AnswerEngine | None = None
        self.vision = None                      # 读屏解题，第一次用到才初始化（不截图不加载）
        self.last_question = ""
        self.last_answer = ""                   # 最近一条答案，剪贴板监听拿它防自激
        self.pending_question = ""              # 自动回答关闭时攒下的最新一条
        self.recent: collections.deque[str] = collections.deque(maxlen=20)
        self.auto_answer = True                 # 由 UI 同步
        self.answer_count = 0                   # 已答几题（界面仪表盘用）
        self.last_error = ""                    # 最近一次失败的人话说明，成功即清空
        self.ttft_history: list[float] = []     # 最近若干次首字延迟
        self.min_rms = max(0.0, C.get_float(cfg, "audio.min_segment_rms", 0.006))
        # 断句补齐：对方一句话被呼吸停顿切成两三截时，等一小会儿把后续段拼回来再答，
        # 别把「也就是说……」这种半句当新问题答一遍。
        self.merge_s = max(0.0, C.get_float(cfg, "audio.merge_s", 0.9))
        self.merge_max_chars = max(20, C.get_int(cfg, "audio.merge_max_chars", 120))
        self.merge_max_segs = max(1, C.get_int(cfg, "audio.merge_max_segments", 4))
        # 短句一律等一等：识别会给半句话自动补上「？」「。」，光看标点分不出「问完了」
        # 和「被呼吸停顿切断」（实测半句「你在项目里怎么解决大模型回答？」15 字带问号）。
        self.merge_wait_chars = max(0, C.get_int(cfg, "audio.merge_wait_below_chars", 22))
        self._carry = None                      # 判定为「新问题」的下一段，留给主循环下一次处理

    # ---------------------------------------------------------- 外部控制
    def stop(self) -> None:
        self._cancel_gen.set()
        self._stop.set()

    def cancel_generation(self) -> bool:
        """打断当前正在流式生成的回答（若正在生成返回 True）。"""
        if self._generating.is_set():
            self._cancel_gen.set()
            return True
        return False

    def set_auto(self, value: bool) -> None:
        self.auto_answer = bool(value)

    def ask_text(self, text: str) -> None:
        t = (text or "").strip()
        if not t:
            self.answer_latest()
            return
        self.cancel_generation()
        self._actions.put(("text", t))

    def answer_latest(self) -> None:
        self.cancel_generation()
        self._actions.put(("latest", None))

    def reanswer(self, index: int) -> None:
        self.cancel_generation()
        self._actions.put(("reanswer", int(index)))

    def solve_screen(self, hint: str = "") -> None:
        """读屏解题：截当前屏幕交给视觉模型。和语音走同一个队列，答案不会两条一起流。"""
        self.cancel_generation()
        self._actions.put(("vision", (hint or "").strip()))

    def reload_backends(self, cfg: dict | None = None) -> None:
        """界面里改了 Key / 模型 / Base URL 后调它：不用重启面试就换上新配置。"""
        if cfg is not None:
            self.cfg = cfg
        self._actions.put(("reload", None))

    def reset_context(self) -> int:
        n = self.engine.reset() if self.engine else 0
        print(f"[ctx] 已清空 {n} 轮上文", flush=True)
        self._status(f"已清空 {n} 轮上文" if n else "上文本来就是空的")
        self.ui.sig_clear.emit()
        return n

    def reload_profile(self, profile: Profile) -> None:
        self.profile = profile
        if self.engine:
            self.engine.reload_profile(profile)

    # ---------------------------------------------------------- 工具
    def _status(self, text: str) -> None:
        print(f"[status] {text}", flush=True)
        try:
            self.ui.sig_status.emit(text)
        except Exception:
            pass

    def _emit_busy(self, busy: bool) -> None:
        sig = getattr(self.ui, "sig_busy", None)
        if sig is not None:
            try:
                sig.emit(bool(busy))
            except Exception:
                pass

    def _remember(self, text: str) -> None:
        if text and (not self.recent or self.recent[-1] != text):
            self.recent.append(text)

    def _asr_loop(self) -> None:
        """后台预识别线程：LLM 正在流式吐字时，下一段音频并行转写。"""
        self._asr_ready.wait()
        while not self._stop.is_set():
            try:
                item = self.q.get(timeout=0.3)
            except queue.Empty:
                continue
            seg, ts, pre = self._unpack(item)
            if pre:
                self._ready_q.put((seg, pre, ts))
                continue
            self._asr_inflight_ts = ts
            self._asr_busy.set()
            try:
                text = self._recognize(seg)
            finally:
                self._asr_inflight_ts = 0.0
                self._asr_busy.clear()
            if text:
                self._ready_q.put((seg, text, ts))

    # ---------------------------------------------------------- 主循环
    def run(self) -> None:
        self._status("加载识别模型…")
        try:
            asr = build_asr(self.cfg)
            with self._asr_lock:
                self.asr = asr
        except Exception as e:  # noqa: BLE001
            msg = f"识别后端不可用：{e}"
            print(msg, flush=True)
            self._status(msg.replace("\n", " ")[:200])
            return
        try:
            self.engine = AnswerEngine(self.cfg, self.profile)
        except Exception as e:  # noqa: BLE001
            self._status(f"LLM 客户端初始化失败：{e}")
            return
        self._asr_ready.set()
        self._asr_thread = threading.Thread(
            target=self._asr_loop, daemon=True, name="asr-prefetch"
        )
        self._asr_thread.start()
        if self.engine.missing_key:
            # 别再让「就绪」把这条警告盖掉：以前这里先报一行、下一行就被覆盖，
            # 结果用户只看到 就绪，然后每道题都在后台 401。
            self.last_error = f"未配置 {self.engine.key_env}，答案不会生成"
            self._status(f"⚠ {self.last_error} · 识别正常（ASR={self.asr.name}）")
            print(f"[llm] 警告：{self.last_error}", flush=True)
        p = self.profile
        extra = ""
        if p and (p.resume or p.jd or p.notes_count()):
            extra = f" · 简历{len(p.resume)}字/JD{len(p.jd)}字/面经{p.notes_count()}条"
        if not self.engine.missing_key:
            self._status(f"就绪 · ASR={self.asr.name} · LLM={self.engine.model}{extra}")

        while not self._stop.is_set():
            # 手动请求优先
            try:
                kind, payload = self._actions.get_nowait()
                self._handle_action(kind, payload)
                continue
            except queue.Empty:
                pass

            item = None
            if self._carry is not None:
                item, self._carry = self._carry, None
            else:
                try:
                    item = self._ready_q.get(timeout=0.3)
                except queue.Empty:
                    continue
            seg, ts, pre = self._unpack(item)
            self._on_segment(seg, pre, ts)

    def _reload_backends(self) -> None:
        try:
            with self._asr_lock:
                old = getattr(self.asr, "name", "?")
            new_asr = build_asr(self.cfg)
            with self._asr_lock:
                self.asr = new_asr
            print(f"[asr] 已切换 {old} → {new_asr.name}", flush=True)
        except Exception as e:  # noqa: BLE001
            self._status(f"⚠ 识别后端切换失败：{e}")
            print(f"[asr] 切换失败: {e}", flush=True)
        self.vision = None  # 下次读屏按最新配置重建
        try:
            with self._asr_lock:
                asr_name = getattr(self.asr, "name", "?")
            if self.engine and self.engine.reload_key(self.cfg):
                self.last_error = ""
                print(
                    f"[llm] 已重载客户端 base={self.engine.base_url} model={self.engine.model}",
                    flush=True,
                )
                self._status(f"就绪 · ASR={asr_name} · LLM={self.engine.model}")
            elif self.engine:
                self._status(f"⚠ 还没填 {self.engine.key_env}，答案不会生成")
        except Exception as e:  # noqa: BLE001
            self._status(f"⚠ 大模型客户端重载失败：{e}")
            print(f"[llm] 重载失败: {e}", flush=True)

    def _handle_action(self, kind: str, payload) -> None:
        if kind == "text":
            q = str(payload)
            self._remember(q)
            self._generate(q, source="手动")
        elif kind == "latest":
            q = self.pending_question or (self.recent[-1] if self.recent else "")
            if not q:
                self._status("还没有识别到问题，等对方开口或手动输入")
                return
            self._generate(q, source="最新")
        elif kind == "reanswer":
            idx = int(payload)  # 1 = 最近一条
            if not self.recent:
                self._status("还没有可重答的转录")
                return
            if idx < 1 or idx > len(self.recent):
                self._status(f"只有 {len(self.recent)} 条转录，没有第 {idx} 条")
                return
            q = self.recent[-idx]
            self._status(f"重答第 {idx} 条：{q[:28]}")
            self._generate(q, source=f"重答{idx}")
        elif kind == "reload":
            self._reload_backends()
        elif kind == "vision":
            self._on_vision(str(payload or ""))

    # 注意：不要叫 _handle / _stop，threading.Thread 在 3.13 用它们做内部句柄
    @staticmethod
    def _unpack(item: object) -> "tuple[np.ndarray, float, str]":
        """队列项可能是 (seg, ts) / 带走时留下的 (seg, text, ts) / 裸 seg（老脚本）。"""
        if isinstance(item, tuple):
            if len(item) >= 3:
                return item[0], float(item[2] or 0.0), str(item[1] or "")
            if len(item) == 2:
                return item[0], float(item[1] or 0.0), ""
            return item[0], 0.0, ""
        return item, 0.0, ""            # type: ignore[return-value]

    def _next_ready(self, remain: float, prev_ts: float):
        """取下一条已转写好的段；若在 merge 窗口内恰好有段正在识别，短暂等它转完。"""
        try:
            return self._ready_q.get(timeout=remain)
        except queue.Empty:
            inflight_ts = self._asr_inflight_ts
            if self._asr_busy.is_set() and (
                not prev_ts or not inflight_ts or (inflight_ts - prev_ts) <= self.merge_s
            ):
                deadline = time.time() + 4.0
                while self._asr_busy.is_set() and not self._stop.is_set():
                    left = deadline - time.time()
                    if left <= 0:
                        break
                    try:
                        return self._ready_q.get(timeout=min(0.15, left))
                    except queue.Empty:
                        continue
                try:
                    return self._ready_q.get_nowait()
                except queue.Empty:
                    return None
            return None

    def _on_segment(self, seg: np.ndarray, pre: str = "", ts: float = 0.0) -> None:
        assert self.engine is not None
        text = pre or self._recognize(seg)
        if not text:
            return

        # 一句完整的话（有句末标点）就直接答；没说完的等 merge_s，把后续段拼回来
        t0 = time.time()
        segs = 1
        while (
            self.merge_s > 0
            and segs < self.merge_max_segs
            and len(text) < self.merge_max_chars
            and self._actions.empty()
            # 已经拼过一次就继续把剩下的半截收完（总等待仍受 merge_s 约束，不多花时间）
            and (segs > 1 or self._needs_more(text))
        ):
            remain = self.merge_s - (time.time() - t0)
            if remain <= 0:
                break
            item = self._next_ready(remain, ts)
            if item is None:
                break
            nxt_seg, nxt_ts, nxt_pre = self._unpack(item)
            # 队列里堆着后面的题，不代表它们是同一句：只有静音间隔 < merge_s 才算被切断。
            if ts and nxt_ts and (nxt_ts - ts) > self.merge_s:
                self._carry = (nxt_seg, nxt_pre, nxt_ts)
                break
            nxt = nxt_pre or self._recognize(nxt_seg)
            if not nxt:
                continue
            if self._is_continuation(text, nxt):
                # 被停顿切断时识别常给半句补一个问号/句号，拼回去要把这个假收尾去掉
                head = text.rstrip()
                while head and head[-1] in "。！？?!，,、…":
                    head = head[:-1]
                text = (head + nxt) if not _needs_space(head, nxt) else (head + " " + nxt)
                segs += 1
                ts = nxt_ts or ts
                t0 = time.time()   # 每拼一段重新计等待：识别本身要 0.3~0.5s，不该吃掉合并窗口
                print(f"[asr] 拼接成一句（{segs} 段）：{text}", flush=True)
            else:
                self._carry = (nxt_seg, nxt, nxt_ts)
                break

        text = text.strip()
        if len(text) < 2:
            return
        if text == self.last_question:
            print("[asr] 与上一问完全一致，跳过", flush=True)
            return
        self.last_question = text
        self._remember(text)
        # 控制台里给每道题一个显眼的分隔行，往上翻历史时一眼能找到
        print(f"\n———————— Q{self.answer_count + 1} ————————\n{text}", flush=True)

        if not self.auto_answer:
            self.pending_question = text
            self.ui.sig_question.emit(text)
            self._status("识别到问题（自动回答已关）· 按 Ctrl+Alt+A 或点发送来作答")
            return
        self._generate(text, source="语音")

    # -- 识别一段音频，返回文本（太安静/太短都返回空）
    def _recognize(self, seg: np.ndarray) -> str:
        if seg is None or not getattr(seg, "size", 0):
            return ""
        rms = float(np.sqrt(np.mean(seg.astype(np.float32) ** 2)))
        if rms < self.min_rms:
            print(f"[asr] 段太安静（rms={rms:.4f} < {self.min_rms:.4f}），跳过", flush=True)
            return ""
        with self._asr_lock:
            asr = self.asr
        t0 = time.time()
        try:
            text = asr.transcribe(seg) if asr else ""
        except Exception as e:  # noqa: BLE001
            self._status(f"识别失败：{type(e).__name__}: {e}")
            return ""
        text = (text or "").strip()
        if len(text) < 2:
            return ""
        _cost = getattr(asr, "last_cost", 0) or 0
        _tail = f" · {_cost:.4f} 元" if _cost else ""
        print(f"[asr] {time.time() - t0:.2f}s{_tail} «{text}»", flush=True)
        return text

    def _needs_more(self, text: str) -> bool:
        """这句话像说完了吗？说完就别等，直接答。"""
        t = text.strip()
        if not t:
            return False
        # 短句一律等：识别会给半句话补句号/问号，标点救不了；长句（≥22 字）问号收尾才是真问完
        if len(t) < self.merge_wait_chars:
            return True
        if t[-1] in "。！？!?…~～.；;":
            return False
        if t.startswith(_CONT_HEAD):
            return True
        # 没标点也没收尾词：多半是半句（识别常把句末标点吞掉），等一小会儿
        return True

    def _is_continuation(self, prev: str, nxt: str) -> bool:
        """后一段是前一句的续接，还是一个新问题？

        判断依据优先用「下一段自己像不像一个完整问句」，而不是上一段有没有标点：
        识别会给被停顿切断的半句补上句号/问号，标点根本不可信。
        """
        p, n = prev.strip(), nxt.strip()
        if not n:
            return False
        if n.endswith(("？", "?")) and len(n) >= self.merge_wait_chars:
            return False        # 下一段本身就是个像样的问句 → 新问题
        if n.startswith(_CONT_STRONG):
            return True         # 「也就是说/但是/所以…」开头，肯定接着上一句
        if len(p) >= self.merge_wait_chars and p.endswith(("？", "?")):
            return False        # 上一段够长且问号收尾，是真问完了
        return True

    # ---------------------------------------------------------- 生成
    def _generate(self, question: str, source: str = "") -> None:
        assert self.engine is not None
        self.pending_question = ""
        if self.engine.turns:
            print(f"[ctx] 携带上文 {self.engine.turns} 轮", flush=True)
        self.ui.sig_question.emit(question)
        self._status(f"{source}识别 {len(question)} 字 · 生成答案…")

        t0 = time.time()
        parts: list[str] = []
        failure = ""
        cancelled = False
        self._cancel_gen.clear()
        self._generating.set()
        self._emit_busy(True)
        try:
            for piece in self.engine.stream(question, cancel_event=self._cancel_gen):
                parts.append(piece)
                self.ui.sig_delta.emit(piece)
            cancelled = bool(self.engine.last_cancelled or self._cancel_gen.is_set())
        except Exception as e:  # noqa: BLE001
            if self._cancel_gen.is_set():
                cancelled = True
            else:
                failure = hint_for(e)
                self.ui.sig_delta.emit(f"\n[生成中断] {failure}")
                # 全程只留一行能看懂的日志；traceback 只在 DEBUG 下打，避免刷屏
                print(f"[llm] 失败 {type(e).__name__}: {failure}", flush=True)
                if os.environ.get("COPILOT_DEBUG"):
                    traceback.print_exc()
        finally:
            self._generating.clear()
            self._emit_busy(False)

        answer = "".join(parts).strip()
        cost = time.time() - t0
        ttft = self.engine.last_ttft
        if cancelled:
            self.ui.sig_delta.emit("\n[已停止]")
            print(f"[llm] 已停止 {cost:.2f}s（保留 {len(answer)} 字，未写入上下文）", flush=True)
            self._status("已停止生成")
            return
        if answer:
            self.answer_count += 1
            self.last_error = ""
            self.last_answer = answer
            if ttft:
                self.ttft_history.append(ttft)
                self.ttft_history = self.ttft_history[-40:]
        elif failure:
            self.last_error = failure
        print(f"[llm] {cost:.2f}s 首字{ttft:.2f}s\n{answer}\n", flush=True)

        if answer and self.recorder:
            self.recorder.add_qa(question, answer)
        if failure or not answer:
            # 失败就别演「就绪」了，让人一眼看见这一题没成
            self._status(f"⚠ 答案生成失败 · {self.last_error or '空回答'}（按 Ctrl+Alt+1~4 或点重答）")
            return
        notes_n = self.engine.profile.notes_count() if self.engine.profile else 0
        self._status(
            f"就绪 · 上文 {self.engine.turns} 轮 · 首字 {ttft:.1f}s · 共 {cost:.1f}s"
            + (f" · 面经 {notes_n} 条" if notes_n else "")
        )

    # ---------------------------------------------------------- 读屏解题
    def _on_vision(self, hint: str = "") -> None:
        """截图 → 视觉模型 → 浮层。和语音那一路互不干扰，但共用同一个答案框。"""
        if self.vision is None:
            try:
                from .vision import VisionSolver

                self.vision = VisionSolver(self.cfg)
            except Exception as e:  # noqa: BLE001
                self._status(f"⚠ 读屏初始化失败：{type(e).__name__}: {e}")
                return
        ok, why = self.vision.available()
        if not ok:
            self.last_error = why
            self._status(f"⚠ 读屏不可用 · {why}")
            return

        question = "📷 读屏解题" + (f"：{hint}" if hint else "：当前屏幕")
        self.ui.sig_question.emit(question)
        self._status("读屏：截图 → 视觉模型解析…")

        t0 = time.time()
        parts: list[str] = []
        failure = ""
        cancelled = False
        self._cancel_gen.clear()
        self._generating.set()
        self._emit_busy(True)
        try:
            for piece in self.vision.stream(hint, cancel_event=self._cancel_gen):
                parts.append(piece)
                self.ui.sig_delta.emit(piece)
            cancelled = bool(self.vision.last_cancelled or self._cancel_gen.is_set())
        except Exception as e:  # noqa: BLE001
            if self._cancel_gen.is_set():
                cancelled = True
            else:
                failure = hint_for(e)
                self.ui.sig_delta.emit(f"\n[读屏失败] {failure}")
                print(f"[vision] 失败 {type(e).__name__}: {failure}", flush=True)
                if os.environ.get("COPILOT_DEBUG"):
                    traceback.print_exc()
        finally:
            self._generating.clear()
            self._emit_busy(False)

        answer = "".join(parts).strip()
        cost = time.time() - t0
        ttft = self.vision.last_ttft
        shot = self.vision.last_shot
        if cancelled:
            self.ui.sig_delta.emit("\n[已停止]")
            print(f"[vision] 已停止 {cost:.2f}s", flush=True)
            self._status("已停止读屏")
            return
        if answer:
            self.answer_count += 1
            self.last_error = ""
            self.last_answer = answer
            self.ttft_history.append(ttft or cost)
            self.ttft_history = self.ttft_history[-40:]
            if self.recorder:
                self.recorder.add_qa(question, answer)
            print(
                f"[vision] {cost:.2f}s 首字{ttft:.2f}s 截图={shot.name if shot else '-'}\n{answer}\n",
                flush=True,
            )
            self._status(f"就绪 · 读屏 · 首字 {ttft:.1f}s · 共 {cost:.1f}s")
            return
        self.last_error = failure or "空回答"
        self._status(f"⚠ 读屏没出答案 · {self.last_error}")
