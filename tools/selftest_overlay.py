r"""自检：浮层渲染 + 采集排除状态回读。

用法: python -m tools.selftest_overlay
会把浮层显示 1.5 秒，打印 GetWindowDisplayAffinity 的真实取值，
并把整屏截图存到 build\smoke_overlay.png 供人眼确认渲染效果。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src import config as C  # noqa: E402
from src.overlay import Overlay  # noqa: E402

SAMPLE = (
    "建议先用惰性删除 + 定时补偿，再对空值做短 TTL 缓存。\n"
    "· 空值缓存 60s，防同一个 key 反复打库\n"
    "· 布隆过滤器前置，挡住不存在的 id\n"
    "· 互斥锁只让一个请求回源\n"
    "· 缓存击穿用逻辑过期，避免雪崩\n"
    "· 监控回源 QPS 与命中率，超阈值告警"
)


def main() -> int:
    cfg = C.load_config()
    app = QApplication(sys.argv[:1])
    ov = Overlay(cfg)
    ov.show()
    ov._on_question("缓存穿透你们线上是怎么处理的")
    ov._on_delta(SAMPLE)

    out = Path(__file__).resolve().parent.parent / "build"
    out.mkdir(exist_ok=True)

    def check() -> None:
        print(f"[affinity] {ov.affinity_state()}")
        print(f"[size] {ov.width()}x{ov.height()} opacity={ov.windowOpacity()}")
        screen = QGuiApplication.primaryScreen()
        shot = out / "smoke_screen.png"
        screen.grabWindow(0).save(str(shot))
        # 绕开屏幕抓取，直接让窗口自己渲染自己，用来确认 UI 本身没问题
        widget = out / "smoke_widget.png"
        ov.grab().save(str(widget))
        print(f"[shot] 整屏: {shot}")
        print(f"[shot] 浮层自身: {widget}")
        print("[verdict] 整屏截图里看不到浮层 = 采集排除生效；浮层自身截图正常 = UI 渲染正常")
        app.quit()

    QTimer.singleShot(1500, check)
    return int(app.exec() or 0)


if __name__ == "__main__":
    raise SystemExit(main())