"""给新增的四件套截图：浮层工具栏、手机扫码弹窗、开播检查 6 行。

用途：改完 UI 自己看一眼有没有挤坏。必须用真实平台渲染（offscreen 下中文是方块），
所以本脚本会短暂出现窗口，grab 完就关。

跑法：python -m tools.shot_new
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

from src import config as C  # noqa: E402
from src.app import lan_dialog  # noqa: E402
from src.lan import AnswerServer  # noqa: E402
from src.overlay import Overlay  # noqa: E402
from src.ui.window import MainWindow  # noqa: E402

OUT = C.ROOT / "build"
OUT.mkdir(exist_ok=True)

Q = "面试官：你简历里写了做过 RAG，为什么检索要用 IDF 加权的关键词，而不是直接上向量检索？"
A = (
    "因为面试场景对延迟最敏感，向量检索要先跑 embedding 再算相似度，一次至少几百毫秒，"
    "还得为 300MB 依赖腾地方；我这套是纯 Python 分词加 IDF 打分，241 条面经里挑 3 条只要几毫秒，"
    "而且冻在本地、断网也能用。真要说不足，是同义词召回不如向量，词面不重合就会漏，"
    "所以我把每条面经的问题行也一起索引了，靠它把语义兜回来。"
)


def shot_overlay(cfg: dict) -> Path:
    o = Overlay(cfg)
    o.sig_question.emit(Q)
    for piece in A:
        o.sig_delta.emit(piece)
    o.sig_status.emit("就绪 · 扬声器 (Senary Audio) · 上下文 3/10")
    o.resize(620, 520)
    o.show()
    QApplication.processEvents()
    for _ in range(3):
        QApplication.processEvents()
    p = OUT / "ui_overlay_new.png"
    o.grab().save(str(p))
    o.hide()
    return p


def shot_lan_dialog(cfg: dict) -> Path:
    srv = AnswerServer(cfg)
    url = srv.start()
    host = QWidget()
    host.resize(1, 1)
    dlg = lan_dialog(host, url, srv.token, on_copy=lambda m: None)
    dlg.show()
    for _ in range(3):
        QApplication.processEvents()
    p = OUT / "ui_lan_dialog.png"
    dlg.grab().save(str(p))
    dlg.close()
    srv.stop()
    return p


def shot_readiness(cfg: dict) -> Path:
    w = MainWindow(cfg)
    w.load_settings_view(cfg, [], True)
    w.set_readiness(
        {
            "device": ("自动选择（按音量挑）", True, ""),
            "asr": ("small · 本地", True, ""),
            "key": ("已配置", True, ""),
            "profile": ("简历 1642 字 · 面经 200 条", True, ""),
            "lan": ("172.20.10.3:8060 · 码 UWPEKW", True, ""),
            "vision": ("可用 · deepseek-flash · 截图上限 1280px", True, ""),
        }
    )
    w.goto(0)          # 开播检查在「开始面试」页
    w.resize(1180, 780)
    w.show()
    for _ in range(4):
        QApplication.processEvents()
    p = OUT / "ui_readiness.png"
    w.grab().save(str(p))
    w.goto(3)          # 设置页：读屏 / 手机 / 剪贴板那张卡
    for _ in range(3):
        QApplication.processEvents()
    p2 = OUT / "ui_settings_ext.png"
    w.grab().save(str(p2))
    w.hide()
    return p


def main() -> int:
    app = QApplication(sys.argv)
    cfg = C.load_config()
    for fn in (shot_overlay, shot_lan_dialog, shot_readiness):
        try:
            print(f"[shot] {fn.__name__} → {fn(cfg)}", flush=True)
        except Exception as e:  # noqa: BLE001
            import traceback

            print(f"[shot] {fn.__name__} 失败: {type(e).__name__} {e}", flush=True)
            traceback.print_exc()
    QTimer.singleShot(0, lambda: app.exit(0))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())