"""一秒就走的小提示窗（保存成功之类）。

为什么要单独开一个窗口，而不是只改界面里的状态行：
点「保存设置」之后用户的注意力常常还在按钮附近，状态行在页面底部，
容易看不见。这里在屏幕上方弹一个 1 秒的卡片，看完自动消失。

两个细节：
- 不抢焦点（`WA_ShowWithoutActivating` + `WindowDoesNotAcceptFocus`），
  否则正在打字的地方会掉光标；
- 走采集排除（`WDA_EXCLUDEFROMCAPTURE`），共享屏幕时对方看不到，
  否则「保存成功」四个字反而把工具暴露了。
"""

from __future__ import annotations

from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    Qt,
    QTimer,
)
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from .overlay import set_display_affinity

_KEEP: list["Toast"] = []  # 防止被 GC 掉


class Toast(QWidget):
    """圆角深色卡片，底部一条进度线，到点自己关。"""

    def __init__(self, text: str, ms: int = 1000, ok: bool = True) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setWindowOpacity(0.0)
        self._text = text
        self._ok = ok
        self._ms = max(200, ms)
        self._fade: QPropertyAnimation | None = None
        self._life: float = 0.0
        self._closed = False

        f = QFont()
        f.setPointSizeF(11.5)
        f.setBold(True)
        self.setFont(f)

        fm = self.fontMetrics()
        w = max(180, fm.horizontalAdvance(text) + 92)
        self.resize(w, 52)

        self._tick = QTimer(self)
        self._tick.setInterval(40)
        self._tick.timeout.connect(self._on_tick)

    # -- 画 -----------------------------------------------------------------
    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = self.rect().adjusted(1, 1, -1, -1)

        path = QPainterPath()
        path.addRoundedRect(float(r.x()), float(r.y()), float(r.width()), float(r.height()), 14.0, 14.0)
        p.fillPath(path, QColor(18, 21, 32, 245))
        p.setPen(QColor(108, 92, 231, 50))
        p.drawPath(path)

        # 左边一个圆底勾（或感叹号）
        cy = r.center().y()
        cx = r.x() + 28
        tone = QColor(0, 184, 148) if self._ok else QColor(255, 107, 107)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(tone.red(), tone.green(), tone.blue(), 46))
        p.drawEllipse(QPoint(cx, cy), 13, 13)

        # 注意：上面 setPen(NoPen) 之后 p.pen() 里 style 是 NoPen，改颜色也画不出来，
        # 必须新建一支笔。
        pen = QPen(tone)
        pen.setWidthF(2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if self._ok:
            p.drawLine(cx - 5, cy, cx - 1, cy + 4)
            p.drawLine(cx - 1, cy + 4, cx + 6, cy - 5)
        else:
            p.drawLine(cx, cy - 6, cx, cy + 1)
            p.drawPoint(cx, cy + 5)

        p.setPen(QColor(233, 238, 247))
        tr = r.adjusted(48, 0, -14, 0)
        p.drawText(tr, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self._text)

        # 底部走完就消失的进度条，让人知道它会自己关
        if self._life > 0:
            frac = min(1.0, self._life / self._ms)
            bar = r.adjusted(16, r.height() - 8, -16, -6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(48, 56, 74))
            p.drawRoundedRect(bar, 1.5, 1.5)
            p.setBrush(tone)
            p.drawRoundedRect(
                bar.adjusted(0, 0, -int(bar.width() * (1 - frac)), 0), 1.5, 1.5
            )

    # -- 生命周期 ------------------------------------------------------------
    def show_at_top(self, ms: int | None = None) -> None:
        if ms:
            self._ms = max(200, ms)
        screen = QGuiApplication.screenAt(QPoint(*_cursor_pos())) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + max(40, int(geo.height() * 0.12))
        self.move(x, y)
        self.show()
        try:  # 共享屏幕时不能露出来
            set_display_affinity(int(self.winId()), 0x11)
        except Exception:  # noqa: BLE001
            pass
        self._life = 0.0
        self._tick.start()
        self._fade_to(1.0, 130)
        QTimer.singleShot(self._ms, self._start_out)

    def _on_tick(self) -> None:
        self._life = min(float(self._ms), self._life + 40.0)
        self.update()

    def _start_out(self) -> None:
        self._tick.stop()
        self._fade_to(0.0, 190)
        QTimer.singleShot(200, self.close)

    def _fade_to(self, target: float, ms: int) -> None:
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(ms)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(target)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.start()

    def closeEvent(self, e) -> None:  # noqa: N802
        self._closed = True
        if self in _KEEP:
            _KEEP.remove(self)
        super().closeEvent(e)


def _cursor_pos() -> tuple[int, int]:
    pos = QGuiApplication.primaryScreen().geometry().center()
    w = QApplication.activeWindow()
    if w is not None:
        pos = w.frameGeometry().center()
    return (pos.x(), pos.y())


def show(text: str, ms: int = 1000, ok: bool = True) -> Toast:
    """弹一个（同一时刻只有一个：新的会顶掉旧的）。"""
    for old in list(_KEEP):
        old.close()
    t = Toast(text, ms=ms, ok=ok)
    _KEEP.append(t)
    t.show_at_top()
    return t