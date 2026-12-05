"""全局热键格式化、主线程桥接与注册。"""
from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from .safeslot import guard


class HotkeyBridge(QObject):
    """把 keyboard 监听线程的热键回调切回 Qt 主线程执行。"""

    triggered = pyqtSignal(object)


def fmt_hotkey(combo: object) -> str:
    parts = [p.strip() for p in str(combo or "").split("+") if p.strip()]
    return "+".join(p.upper() if len(p) == 1 else p.capitalize() for p in parts)


def short_hotkey(combo: object) -> str:
    raw = str(combo or "").strip().lower()
    if raw.startswith("ctrl+alt+") and "+" not in raw[9:]:
        tail = raw[9:].strip()
        return tail.upper() if len(tail) == 1 else tail.capitalize()
    return fmt_hotkey(combo)


def hotkey_summary(cfg: dict) -> str:
    hk = cfg.get("hotkeys") or {}
    items: list[str] = []
    for k, label in (("ask", "答最新"), ("copy", "复制")):
        if hk.get(k):
            items.append(f"{short_hotkey(hk.get(k))} {label}")
    ans_keys = [
        short_hotkey(hk.get(f"answer_{i}")) for i in range(1, 5) if hk.get(f"answer_{i}")
    ]
    if ans_keys == ["1", "2", "3", "4"]:
        items.append("1~4 重答")
    elif ans_keys:
        items.append(f"{'/'.join(ans_keys)} 重答")
    for k, label in (
        ("solve_screen", "读屏"),
        ("lan_page", "扫码"),
        ("toggle_visible", "显隐"),
        ("clear", "清屏"),
        ("clear_context", "清上文"),
        ("click_through", "穿透"),
        ("panic", "退出"),
    ):
        if hk.get(k):
            items.append(f"{short_hotkey(hk.get(k))} {label}")
    return "　".join(items) or "未配置热键"


def register_hotkeys(cfg: dict, bridge: HotkeyBridge, handlers: dict) -> None:
    """把配置里的热键逐条注册到全局钩子，回调统一投递到 Qt 主线程。"""
    @guard
    def _dispatch(fn) -> None:
        fn()

    bridge.triggered.connect(_dispatch)
    try:
        import keyboard  # type: ignore

        hk = cfg.get("hotkeys") or {}
        mapping = [
            (hk.get("toggle_visible"), handlers["toggle_visible"], "显隐"),
            (hk.get("clear"), handlers["clear"], "清屏"),
            (hk.get("clear_context"), handlers["clear_context"], "清上文"),
            (hk.get("click_through"), handlers["click_through"], "鼠标穿透"),
            (hk.get("ask"), handlers["ask"], "答最新"),
            (hk.get("copy"), handlers["copy"], "复制"),
        ]
        for i in range(1, 5):
            mapping.append(
                (hk.get(f"answer_{i}"), handlers[f"answer_{i}"], f"重答{i}")
            )
        mapping.append((hk.get("solve_screen"), handlers["solve_screen"], "读屏"))
        mapping.append((hk.get("lan_page"), handlers["lan_page"], "扫码"))
        mapping.append((hk.get("panic"), handlers["panic"], "退出"))

        done, failed = [], []
        for combo, fn, name in mapping:
            if not combo:
                continue
            try:
                keyboard.add_hotkey(
                    str(combo),
                    lambda f=fn: bridge.triggered.emit(f),
                    suppress=False,
                )
                done.append(f"{name}={combo}")
            except Exception as e:  # noqa: BLE001
                failed.append(f"{name}={combo}({e})")
        print(f"[hotkey] 已注册 {len(done)} 组：{' · '.join(done) or '无'}", flush=True)
        if failed:
            print(f"[hotkey] 注册失败 {len(failed)} 组：{' · '.join(failed)}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[hotkey] 注册失败: {e}", flush=True)
