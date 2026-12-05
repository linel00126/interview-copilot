"""托盘图标的几套「伪装」。

面试时任务栏 / 托盘里出现一个面试助手图标是很扎眼的。这里用 QPainter 现画几个
系统工具长相的图标（音乐、音量、WiFi、盾牌、人物、极简点），右键菜单一键换。

全部运行时绘制，不新增图片资源——打包体积一点不变。
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QByteArray, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap

# 官方蓝牙标（simple-icons, CC0）：一个圆盘，中间是蓝牙符文
_BT_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M12 0C6.76 0 3.1484 '
    b'2.4895 3.1484 12S6.76 24 12 24c5.24 0 8.8516-2.4895 8.8516-12S17.24 0 12 0zm-.7773 '
    b'1.6816l6.2148 6.2149L13.334 12l4.1035 4.1035-6.2148 6.2149V14.125l-3.418 3.42-1.2422'
    b'-1.2442L10.8515 12l-4.289-4.3008 1.2422-1.2441 3.418 3.4199V1.6816zm1.748 4.2442v3.9'
    b'687l1.9844-1.9843-1.9844-1.9844zm0 8.1816v3.9668l1.9844-1.9844-1.9844-1.9824Z"/></svg>'
)
_BT_BLUE = (0, 130, 252)      # #0082FC，官方品牌蓝
_BT_CACHE: dict[int, QImage] = {}

KINDS = ("app", "bluetooth", "music", "volume", "wifi", "shield", "man", "blank")

LABELS = {
    "app": "本程序图标",
    "bluetooth": "蓝牙",
    "music": "音乐",
    "volume": "音量",
    "wifi": "无线网",
    "shield": "安全",
    "man": "用户",
    "blank": "几乎透明",
}

_INK = "#D7DDE7"      # 浅灰，贴着 Windows 托盘浅色主题
_INK_DARK = "#D7DDE7"


def _canvas(size: int = 64) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    return pm, p


def _pen(w: float = 4.5) -> QPen:
    pen = QPen(QColor(_INK))
    pen.setWidthF(w)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _music(p: QPainter) -> None:
    p.setPen(_pen(4.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    # 两根符干 + 顶部横梁
    p.drawLine(QPointF(26, 16), QPointF(26, 44))
    p.drawLine(QPointF(46, 12), QPointF(46, 40))
    p.drawLine(QPointF(26, 16), QPointF(46, 12))
    p.setBrush(QBrush(QColor(_INK)))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(15, 40, 15, 12))   # 左符头
    p.drawEllipse(QRectF(35, 36, 15, 12))   # 右符头


def _volume(p: QPainter) -> None:
    p.setPen(_pen(3.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    body = QPainterPath()
    body.moveTo(14, 26)
    body.lineTo(23, 26)
    body.lineTo(34, 15)
    body.lineTo(34, 49)
    body.lineTo(23, 38)
    body.lineTo(14, 38)
    body.closeSubpath()
    p.setBrush(QBrush(QColor(_INK)))
    p.drawPath(body)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(30, 22, 16, 20), -60 * 16, 120 * 16)
    p.drawArc(QRectF(30, 15, 26, 34), -55 * 16, 110 * 16)


def _wifi(p: QPainter) -> None:
    p.setPen(_pen(4.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(11, 20, 42, 34), 35 * 16, 110 * 16)
    p.drawArc(QRectF(19, 28, 26, 24), 35 * 16, 110 * 16)
    p.setBrush(QBrush(QColor(_INK)))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(28, 42, 8, 8))


def _shield(p: QPainter) -> None:
    p.setPen(_pen(3.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(32, 11)
    path.lineTo(50, 19)
    path.lineTo(50, 33)
    path.cubicTo(50, 44, 41, 51, 32, 54)
    path.cubicTo(23, 51, 14, 44, 14, 33)
    path.lineTo(14, 19)
    path.closeSubpath()
    p.drawPath(path)
    # 中间一个勾
    p.drawLine(QPointF(24, 31), QPointF(30, 38))
    p.drawLine(QPointF(30, 38), QPointF(41, 25))


def _man(p: QPainter) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(_INK)))
    p.drawEllipse(QRectF(23, 12, 18, 18))
    path = QPainterPath()
    path.moveTo(12, 54)
    path.cubicTo(12, 40, 52, 40, 52, 54)
    path.lineTo(12, 54)
    p.drawPath(path)


def _bt_image(size: int) -> QImage:
    """按官方几何画蓝牙标：蓝圆盘 + 白色符文（4 倍超采样再缩，边缘才干净）。"""
    import numpy as np

    from PyQt6.QtSvg import QSvgRenderer

    size = max(8, int(size))
    hit = _BT_CACHE.get(size)
    if hit is not None:
        return hit

    ss = 4
    n = size * ss
    # 1) 官方路径渲染成 alpha 掩码：圆盘=不透明，符文那块是透明
    mask = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(0)
    mp = QPainter(mask)
    mp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    QSvgRenderer(QByteArray(_BT_SVG)).render(mp)
    mp.end()

    raw = np.frombuffer(mask.constBits().asstring(mask.sizeInBytes()), np.uint8)
    alpha = raw.reshape(n, n, 4)[:, :, 3].astype(np.float32) / 255.0

    # 2) 圆盘覆盖度（viewBox 24 里半径 8.85 → 占画布 0.369）
    r = 8.85 / 24.0 * n
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    dist = np.sqrt((xx - (n - 1) / 2.0) ** 2 + (yy - (n - 1) / 2.0) ** 2)
    disc = np.clip((r - dist) / ss + 0.5, 0.0, 1.0)

    # 3) 盘内：符文处露白，其余官方蓝；盘外全透明
    blue = np.array(_BT_BLUE, np.float32)
    white = np.array((255, 255, 255), np.float32)
    rgb = white * (1.0 - alpha)[:, :, None] + alpha[:, :, None] * blue
    a = disc
    out = np.empty((n, n, 4), np.uint8)
    out[:, :, 0] = (rgb[:, :, 2] * a).astype(np.uint8)   # B
    out[:, :, 1] = (rgb[:, :, 1] * a).astype(np.uint8)   # G
    out[:, :, 2] = (rgb[:, :, 0] * a).astype(np.uint8)   # R
    out[:, :, 3] = (a * 255).astype(np.uint8)

    img = QImage(out.data, n, n, n * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
    img = img.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    _BT_CACHE[size] = img
    return img


def _blank(p: QPainter) -> None:
    # 只留一个透明度极低的点：真要找还是能点到，平时看着像托盘上什么都没有
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(QColor(215, 221, 231, 46)))
    p.drawEllipse(QRectF(28, 28, 8, 8))


_PAINTERS = {
    "music": _music,
    "volume": _volume,
    "wifi": _wifi,
    "shield": _shield,
    "man": _man,
    "blank": _blank,
}


def make(kind: str = "app", size: int = 64) -> QIcon:
    kind = (kind or "app").strip().lower()
    if kind == "app":
        ico = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
        if ico.exists():
            try:
                return QIcon(str(ico))
            except Exception:  # noqa: BLE001
                pass
        # 没有 ico（比如源码跑在别人机器上）就现画一个字母标
        pm, p = _canvas(size)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#2F6FEB")))
        p.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), 14, 14)
        p.setPen(QColor("white"))
        f = QFont("Microsoft YaHei UI", int(size * 0.4))
        f.setBold(True)
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "IC")
        p.end()
        return QIcon(pm)

    if kind == "bluetooth":
        return QIcon(QPixmap.fromImage(_bt_image(size)))

    fn = _PAINTERS.get(kind)
    if fn is None:
        return make("app", size)
    pm, p = _canvas(size)
    fn(p)
    p.end()
    return QIcon(pm)


def all_icons(size: int = 64) -> dict[str, QIcon]:
    return {k: make(k, size) for k in KINDS}