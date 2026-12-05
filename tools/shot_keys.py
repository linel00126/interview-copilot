"""截「设置 → 大模型 / 识别」两块，检查新加的 Key、Base URL、模型、测一下有没有挤坏。

跑法：python -m tools.shot_keys
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src import config as C  # noqa: E402
from src.ui.window import MainWindow  # noqa: E402

OUT = C.ROOT / "build"
OUT.mkdir(exist_ok=True)


def main() -> int:
    app = QApplication(sys.argv)
    cfg = C.load_config()
    w = MainWindow(cfg)
    w.load_settings_view(cfg, ["扬声器 (Senary Audio)"], True)
    w.set_scale(100)
    w.show()

    def grab() -> None:
        w.goto(3)
        QTimer.singleShot(400, lambda: _save(w))

    QTimer.singleShot(600, grab)
    app.exec()
    return 0


def _save(w: MainWindow) -> None:
    p = OUT / "ui_keys.png"
    w.grab().save(str(p), "PNG")
    print(f"saved {p}")
    w.hide()
    # 有可见窗口时 app.quit() 不会真的退出，必须 exit(0)
    QApplication.instance().exit(0)


if __name__ == "__main__":
    raise SystemExit(main())
