"""主界面配色、QSS 样式与可复用自定义控件。"""
from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

ACCENT = "#6C5CE7"
ACCENT_L = "#A29BFE"
ACCENT2 = "#00B894"
BG = "#0D0F14"
BG2 = "#121520"
SIDEBAR_BG = "#0E1018"
CARD = "#161923"
CARD_HI = "#1A1E2E"
TEXT = "#E8ECF4"
TEXT2 = "#CDD3E0"
MUTED = "#6B7394"
OK = "#00B894"
WARN = "#FDCB6E"
BAD = "#FF6B6B"
BORDER = "rgba(255,255,255,0.06)"
BORDER_HI = "rgba(108,92,231,0.30)"

QSS = f"""
QWidget {{
    background: transparent;
    color: {TEXT};
    font-family: "Microsoft YaHei UI", "Segoe UI", "SF Pro Display";
    font-size: 13px;
}}
#Root {{ background: {BG}; }}
#Sidebar {{
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
        stop:0 #12141D, stop:0.5 #0E1018, stop:1 #0A0C13);
    border-right: 1px solid rgba(255,255,255,0.05);
}}
#TitleBar {{
    background: rgba(255,255,255,0.012);
    border-bottom: 1px solid rgba(255,255,255,0.05);
}}
#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 16px;
}}
#CardHi {{
    background: {CARD_HI};
    border: 1px solid {BORDER_HI};
    border-radius: 16px;
}}
QLabel#H1 {{ font-size: 28px; font-weight: 700; letter-spacing: -0.3px; }}
QLabel#H2 {{ font-size: 15px; font-weight: 600; }}
QLabel#Muted {{ color: {MUTED}; font-size: 12px; }}
QLabel#Big {{ font-size: 22px; font-weight: 700; }}
QLabel#Chip {{
    color: {MUTED}; font-size: 11px; padding: 3px 10px;
    border: 1px solid rgba(255,255,255,0.08); border-radius: 10px;
    background: rgba(255,255,255,0.03);
}}
QPushButton {{
    background: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 10px;
    padding: 8px 16px;
    color: {TEXT};
    font-weight: 500;
}}
QPushButton:hover {{
    background: rgba(108,92,231,0.15);
    border-color: rgba(108,92,231,0.30);
}}
QPushButton:pressed {{ background: rgba(108,92,231,0.25); }}
QPushButton#Primary {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
        stop:0 #6C5CE7, stop:1 #7C6CF7);
    border: none;
    font-size: 15px;
    font-weight: 600;
    border-radius: 12px;
    color: white;
}}
QPushButton#Primary:hover {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
        stop:0 #7C6CF7, stop:1 #8C7CFF);
}}
QPushButton#Primary:pressed {{
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
        stop:0 #5C4CD7, stop:1 #6C5CE7);
}}
QPushButton#Danger {{
    background: rgba(255,107,107,0.14);
    border: 1px solid rgba(255,107,107,0.40);
    color: #FFB4B4;
    border-radius: 12px;
}}
QPushButton#Danger:hover {{
    background: rgba(255,107,107,0.22);
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px dashed rgba(255,255,255,0.14);
    color: {MUTED};
    border-radius: 10px;
}}
QPushButton#Ghost:hover {{
    color: {ACCENT_L};
    border-color: {ACCENT};
    background: rgba(108,92,231,0.08);
}}
QPushButton#Win {{
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 5px 12px;
    color: {MUTED};
}}
QPushButton#Win:hover {{
    background: rgba(255,255,255,0.08);
    color: {TEXT};
}}
QTextEdit, QLineEdit, QComboBox, QListWidget {{
    background: rgba(255,255,255,0.03);
    border: 1px solid rgba(255,255,255,0.07);
    border-radius: 10px;
    padding: 8px 10px;
    selection-background-color: {ACCENT};
    color: {TEXT};
}}
QTextEdit:focus, QLineEdit:focus, QComboBox:focus {{
    border-color: rgba(108,92,231,0.50);
}}
QComboBox QAbstractItemView {{
    background: {CARD_HI};
    color: {TEXT};
    selection-background-color: {ACCENT};
    border-radius: 8px;
    padding: 4px;
}}
QComboBox::drop-down {{
    border: none;
    padding-right: 8px;
}}
QListWidget::item {{
    padding: 8px 10px;
    border-radius: 8px;
    margin: 1px 2px;
}}
QListWidget::item:selected {{
    background: rgba(108,92,231,0.18);
}}
QListWidget::item:hover {{
    background: rgba(255,255,255,0.04);
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 3px;
}}
QScrollBar::handle:vertical {{
    background: rgba(255,255,255,0.12);
    border-radius: 3px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(255,255,255,0.20);
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QCheckBox {{
    spacing: 6px;
    color: {TEXT2};
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid rgba(255,255,255,0.15);
    background: rgba(255,255,255,0.04);
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QSpinBox {{
    background: rgba(255,255,255,0.03);
    border: 1px solid rgba(255,255,255,0.07);
    border-radius: 8px;
    padding: 4px 8px;
    color: {TEXT};
}}
QSpinBox:focus {{ border-color: rgba(108,92,231,0.50); }}
"""


def scaled_qss(pct: int) -> str:
    """按百分比缩放 QSS 里所有 font-size（界面缩放用）。"""
    def repl(m):
        return f"font-size:{max(9, round(int(m.group(1)) * pct / 100))}px"

    return re.sub(r"font-size:\s*(\d+)px", repl, QSS)


def btn(text: str, obj: str = "", checkable: bool = False) -> QPushButton:
    b = QPushButton(text)
    if obj:
        b.setObjectName(obj)
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def label(text: str = "", obj: str = "") -> QLabel:
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    return lb


def card(title: str, desc: str = "", hi: bool = False) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("CardHi" if hi else "Card")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(20, 16, 20, 16)
    lay.setSpacing(8)
    if title:
        lay.addWidget(label(title, "H2"))
    if desc:
        d = label(desc, "Muted")
        d.setWordWrap(True)
        lay.addWidget(d)
    return frame, lay


class Sparkline(QWidget):
    """首字延迟的迷你折线：面试中判断"是不是越来越慢"。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.values: list[float] = []
        self.setFixedHeight(32)
        self.setMinimumWidth(80)

    def push(self, v: float) -> None:
        self.values.append(max(0.02, float(v)))
        self.values = self.values[-24:]
        self.update()

    def clear(self) -> None:
        self.values.clear()
        self.update()

    def paintEvent(self, ev) -> None:
        if not self.values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        mx = max(self.values) or 1.0
        step = w / max(1, len(self.values) - 1)

        fill = QPainterPath()
        for i, v in enumerate(self.values):
            x = i * step
            y = h - 4 - (v / mx) * (h - 10)
            if i == 0:
                fill.moveTo(x, y)
            else:
                fill.lineTo(x, y)
        fill.lineTo(w, h)
        fill.lineTo(0, h)
        fill.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0.0, QColor(108, 92, 231, 50))
        grad.setColorAt(1.0, QColor(108, 92, 231, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawPath(fill)

        path = QPainterPath()
        for i, v in enumerate(self.values):
            x = i * step
            y = h - 4 - (v / mx) * (h - 10)
            path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
        pen = QPen(QColor(ACCENT_L))
        pen.setWidthF(1.8)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        p.setBrush(QColor(ACCENT_L))
        p.setPen(Qt.PenStyle.NoPen)
        last_y = h - 4 - (self.values[-1] / mx) * (h - 10)
        p.drawEllipse(QRectF(w - 3.5, last_y - 2, 5, 5))


class IconNav(QWidget):
    """自绘图标的导航项：图标 + 文字 + pill 高亮。"""

    clicked = pyqtSignal(int)
    GLYPHS = ("play", "doc", "clock", "settings", "log")

    def __init__(self, index: int, text: str, parent=None) -> None:
        super().__init__(parent)
        self.index = index
        self.text = text
        self._active = False
        self._hover = False
        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def set_active(self, v: bool) -> None:
        self._active = v
        self.update()

    def enterEvent(self, ev) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, ev) -> None:
        self._hover = False
        self.update()

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)

    def _glyph(self, p: QPainter, name: str, cx: float, cy: float, s: float, color: QColor) -> None:
        pen = QPen(color)
        pen.setWidthF(1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        h = s / 2
        if name == "play":
            path = QPainterPath()
            path.moveTo(cx - h * 0.55, cy - h * 0.8)
            path.lineTo(cx + h * 0.8, cy)
            path.lineTo(cx - h * 0.55, cy + h * 0.8)
            path.closeSubpath()
            p.setBrush(color)
            p.drawPath(path)
        elif name == "doc":
            p.drawRoundedRect(QRectF(cx - h * 0.65, cy - h * 0.85, h * 1.3, h * 1.7), 2.0, 2.0)
            p.drawLine(int(cx - h * 0.32), int(cy - h * 0.28), int(cx + h * 0.32), int(cy - h * 0.28))
            p.drawLine(int(cx - h * 0.32), int(cy + h * 0.18), int(cx + h * 0.32), int(cy + h * 0.18))
        elif name == "clock":
            p.drawEllipse(QRectF(cx - h * 0.85, cy - h * 0.85, h * 1.7, h * 1.7))
            p.drawLine(int(cx), int(cy - h * 0.5), int(cx), int(cy))
            p.drawLine(int(cx), int(cy), int(cx + h * 0.45), int(cy + h * 0.3))
        elif name == "log":
            p.drawRoundedRect(QRectF(cx - h * 0.85, cy - h * 0.7, h * 1.7, h * 1.4), 2.0, 2.0)
            p.drawLine(int(cx - h * 0.5), int(cy - h * 0.18), int(cx - h * 0.2), int(cy + h * 0.06))
            p.drawLine(int(cx - h * 0.2), int(cy + h * 0.06), int(cx - h * 0.5), int(cy + h * 0.3))
            p.drawLine(int(cx + h * 0.05), int(cy + h * 0.32), int(cx + h * 0.5), int(cy + h * 0.32))
        else:
            for dy, kx in ((-0.55, 0.45), (0.0, -0.35), (0.55, 0.2)):
                y = cy + dy * h
                p.drawLine(int(cx - h * 0.9), int(y), int(cx + h * 0.9), int(y))
                p.setBrush(color)
                p.drawEllipse(QRectF(cx + kx * h - h * 0.22, y - h * 0.22, h * 0.44, h * 0.44))
                p.setBrush(Qt.BrushStyle.NoBrush)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0, 0, self.width(), self.height())

        if self._active:
            grad = QLinearGradient(0, 0, self.width(), 0)
            grad.setColorAt(0.0, QColor(108, 92, 231, 36))
            grad.setColorAt(1.0, QColor(108, 92, 231, 12))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(r.adjusted(6, 3, -6, -3), 10, 10)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 10))
            p.drawRoundedRect(r.adjusted(6, 3, -6, -3), 10, 10)

        if self._active:
            grad2 = QLinearGradient(0, 10, 0, self.height() - 10)
            grad2.setColorAt(0.0, QColor(108, 92, 231, 200))
            grad2.setColorAt(1.0, QColor(162, 155, 254, 200))
            p.setBrush(grad2)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(2, 10, 3, self.height() - 20), 1.5, 1.5)

        icon_color = QColor(ACCENT_L if self._active else MUTED)
        self._glyph(p, self.GLYPHS[self.index], 28, self.height() / 2, 15, icon_color)

        f = QFont("Microsoft YaHei UI", 10)
        f.setBold(self._active)
        p.setFont(f)
        p.setPen(QColor(TEXT if self._active else MUTED))
        p.drawText(QRectF(50, 0, self.width() - 56, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text)


class PulseButton(QPushButton):
    """面试进行中会缓慢呼吸的主按钮。"""

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self._phase = 0.0
        self._on = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._beat)
        self._timer.setInterval(50)

    def set_pulsing(self, on: bool) -> None:
        self._on = on
        if on:
            self._timer.start()
        else:
            self._timer.stop()
            self._phase = 0.0
        self.update()

    def _beat(self) -> None:
        self._phase = (self._phase + 0.04) % 1.0
        self.update()

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        if not self._on:
            return
        import math

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        alpha = int(30 + 50 * (0.5 + 0.5 * math.sin(self._phase * 2 * math.pi)))
        pen1 = QPen(QColor(255, 107, 107, alpha))
        pen1.setWidth(2)
        p.setPen(pen1)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        pen2 = QPen(QColor(255, 107, 107, alpha // 2))
        pen2.setWidth(1)
        p.setPen(pen2)
        p.drawRoundedRect(self.rect().adjusted(3, 3, -3, -3), 10, 10)


class FlowStrip(QWidget):
    """采集 → 识别 → 作答 三步流程条。"""

    STEPS = (("采集", "对方的声音走回环"), ("断句识别", "本地或云端自动兜底"), ("出答案", "流式写进浮层"))

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(90)

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        gap = 28.0
        pw = (w - gap * 2) / 3
        for i, (title, desc) in enumerate(self.STEPS):
            x = i * (pw + gap)
            card_path = QPainterPath()
            card_path.addRoundedRect(QRectF(x, 6, pw, h - 14), 12, 12)
            grad = QLinearGradient(x, 0, x + pw, h)
            grad.setColorAt(0.0, QColor(255, 255, 255, 8))
            grad.setColorAt(1.0, QColor(255, 255, 255, 3))
            p.fillPath(card_path, grad)
            p.setPen(QPen(QColor(255, 255, 255, 14), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(card_path)

            grad2 = QLinearGradient(x + 14, h / 2 - 14, x + 14 + 28, h / 2 + 14)
            grad2.setColorAt(0.0, QColor(108, 92, 231, 60))
            grad2.setColorAt(1.0, QColor(108, 92, 231, 25))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad2)
            p.drawEllipse(QRectF(x + 14, h / 2 - 14, 28, 28))

            f = QFont("Microsoft YaHei UI", 9)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(ACCENT_L))
            p.drawText(QRectF(x + 14, h / 2 - 14, 28, 28), Qt.AlignmentFlag.AlignCenter, str(i + 1))

            f2 = QFont("Microsoft YaHei UI", 10)
            f2.setBold(True)
            p.setFont(f2)
            p.setPen(QColor(TEXT))
            p.drawText(QRectF(x + 52, h / 2 - 22, pw - 60, 20), Qt.AlignmentFlag.AlignVCenter, title)

            f3 = QFont("Microsoft YaHei UI", 8)
            p.setFont(f3)
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(x + 52, h / 2 + 1, pw - 60, 18), Qt.AlignmentFlag.AlignVCenter, desc)

            if i < 2:
                pen = QPen(QColor(108, 92, 231, 120))
                pen.setWidth(2)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                ax = x + pw + gap / 2
                p.drawLine(int(ax - 8), int(h / 2), int(ax + 8), int(h / 2))
                p.drawLine(int(ax + 2), int(h / 2 - 5), int(ax + 8), int(h / 2))
                p.drawLine(int(ax + 2), int(h / 2 + 5), int(ax + 8), int(h / 2))


class ReadinessRow(QWidget):
    """准备度一行：圆点 + 名称 + 状态 + 去修复。"""

    clicked = pyqtSignal()

    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 6, 0)
        self.dot = label("●")
        self.dot.setFixedWidth(16)
        lay.addWidget(self.dot)
        self.title = label(title)
        lay.addWidget(self.title)
        self.value = label("", "Muted")
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.value, 1)
        self.action = label("", "Muted")
        self.action.setFixedWidth(60)
        self.action.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.action)

    def set(self, text: str, ok: bool | None, action: str = "") -> None:
        color = OK if ok else (WARN if ok is None else BAD)
        self.dot.setStyleSheet(f"color:{color}; font-size:12px;")
        self.value.setText(text)
        self.action.setText(action if ok is not True else "")

    def mousePressEvent(self, ev) -> None:
        self.clicked.emit()


class TitleBar(QWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(48)
        self._drag: QPoint | None = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 8, 0)
        lay.setSpacing(10)

        self.mark = QLabel()
        ico = Path(__file__).resolve().parent.parent.parent / "assets" / "app.png"
        if ico.exists():
            self.mark.setPixmap(QIcon(str(ico)).pixmap(22, 22))
        lay.addWidget(self.mark)

        title = label("interview-copilot")
        title.setStyleSheet("font-size:13px; font-weight:600; letter-spacing:0.5px;")
        lay.addWidget(title)
        lay.addWidget(label("v1.5", "Chip"))

        self.state = label("待命", "Chip")
        lay.addWidget(self.state)
        lay.addStretch(1)

        for name, tip, fn in (
            ("—", "收进托盘", lambda: parent.sig_minimize.emit()),
            ("□", "最大化", self._toggle_max),
            ("✕", "关闭", parent.close),
        ):
            b = btn(name, "Win")
            b.setFixedWidth(36)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            lay.addWidget(b)

    def _toggle_max(self) -> None:
        w = self.window()
        w.showNormal() if w.isMaximized() else w.showMaximized()

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.window().frameGeometry().topLeft()

    def mouseMoveEvent(self, ev) -> None:
        if self._drag is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            w = self.window()
            if w.isMaximized():
                w.showNormal()
            w.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev) -> None:
        self._drag = None


class DropTextEdit(QTextEdit):
    """能接住拖进来文件的文本框。"""

    fileDropped = pyqtSignal(str)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e) -> None:
        urls = e.mimeData().urls() if e.mimeData().hasUrls() else []
        if urls:
            self.fileDropped.emit(urls[0].toLocalFile())
            e.acceptProposedAction()
        else:
            super().dropEvent(e)
