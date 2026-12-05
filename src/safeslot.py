"""Qt 槽函数保险丝。

PyQt6 里槽函数抛出未捕获异常会走 qFatal → 进程直接 abort，
pythonw 下没有控制台，表现就是「点一下就没了」。所有接在信号上的
处理函数都用 @guard 包一层：出错只记日志 + 弹一行状态，程序继续跑。
"""
from __future__ import annotations

import functools
import sys
import threading
import traceback

_MAX_TAIL = 12


def _emit(text: str) -> None:
    """一路写日志（logsetup 的 _Tee 会进 logs/app.log），一路进界面日志页。"""
    try:
        print(text, flush=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        from .ui.logbus import BUS

        BUS.sig_line.emit(text)
    except Exception:  # noqa: BLE001
        pass


def report(where: str, exc: BaseException) -> str:
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    lines = [ln for ln in tb.rstrip().splitlines()]
    tail = "\n".join(lines[-_MAX_TAIL:])
    _emit(f"[crash] {where} 出错，已拦住（程序继续跑）：{type(exc).__name__}: {exc}")
    _emit(tail)
    return tail


def guard(fn):
    """把任意槽函数变成「绝不抛出去」的版本。"""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            report(getattr(fn, "__name__", "slot"), e)
            return None

    return wrapper


def install() -> None:
    """兜住非槽路径的异常（主线程兜底、线程、Qt 内部）。"""

    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        _emit(f"[crash] 未捕获异常，已拦住（程序继续跑）：{exc_type.__name__}: {exc}")
        _emit("".join(traceback.format_exception(exc_type, exc, tb))[-1600:])

    sys.excepthook = _hook

    def _thread_hook(args) -> None:
        if args.exc_type is SystemExit:
            return
        _emit(f"[crash] 后台线程 {getattr(args.thread, 'name', '?')} 异常：{args.exc_type.__name__}: {args.exc_value}")
        if args.exc_traceback:
            _emit("".join(traceback.format_tb(args.exc_traceback))[-1200:])

    threading.excepthook = _thread_hook
