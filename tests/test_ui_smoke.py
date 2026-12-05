from __future__ import annotations

import threading
import time

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from src import config as C
from src.hotkeys import HotkeyBridge, fmt_hotkey, hotkey_summary, short_hotkey
from src.overlay import Overlay
from src.ui.window import MainWindow
from src.vision import VisionSolver


def test_hotkey_formatting_and_bridge():
    assert fmt_hotkey("ctrl+alt+h") == "Ctrl+Alt+H"
    assert fmt_hotkey("ctrl+alt") == "Ctrl+Alt"
    assert short_hotkey("ctrl+alt+s") == "S"
    assert short_hotkey("ctrl+alt") == "Ctrl+Alt"
    s = hotkey_summary({"hotkeys": {"ask": "ctrl+alt+a", "toggle_visible": "ctrl+alt"}})
    assert "A 答最新" in s and "Ctrl+Alt 显隐" in s

    app = QApplication.instance() or QApplication([])
    bridge = HotkeyBridge()
    main_tid = threading.get_ident()
    seen = []
    loop = QEventLoop()

    def _on_hit(fn):
        fn()
        loop.quit()

    bridge.triggered.connect(_on_hit)
    th = threading.Thread(target=lambda: bridge.triggered.emit(lambda: seen.append(threading.get_ident())))
    th.start()
    th.join()
    QTimer.singleShot(500, loop.quit)
    loop.exec()
    assert seen == [main_tid]
    app.processEvents()


def test_overlay_and_main_window_smoke():
    app = QApplication.instance() or QApplication([])
    cfg = C.load_config()

    ov = Overlay(cfg)
    ov._on_busy(True)
    assert ov.btn_stop.isEnabled() and ov.btn_stop.isVisibleTo(ov)
    ov._on_busy(False)
    assert not ov.btn_stop.isEnabled()

    mw = MainWindow(cfg)
    assert mw._fit(1120, 780)[0] >= 820
    mw.load_settings_view(cfg, ["Speaker A"], True)
    assert mw.vision_mode.count() == 3
    assert hasattr(mw, "side_hotkey")
    ov.close()
    mw.close()
    app.processEvents()


def test_vision_prune_shots(tmp_path):
    vs = VisionSolver({"vision": {"keep_shots": 2}, "records": {"dir": str(tmp_path)}})
    vs.shots_dir.mkdir(parents=True, exist_ok=True)
    for i in range(4):
        (vs.shots_dir / f"shot_{i}.png").write_bytes(b"png")
        time.sleep(0.02)
    vs._prune_shots()
    assert sorted(p.name for p in vs.shots_dir.glob("*.png")) == ["shot_2.png", "shot_3.png"]
