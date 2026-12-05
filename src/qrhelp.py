"""把一段文本画成二维码（给「手机扫码看答案」用）。

优先用 qrcode 这个纯 Python 库（install.bat 会装，本机已有）。
没装也不炸：返回 None，界面退化成「显示地址 + 6 位连接码」，手输也能连。
"""
from __future__ import annotations

import os


def available() -> bool:
    try:
        import qrcode  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


def qr_pixmap(text: str, box: int = 6, border: int = 2, dark: str = "#0b0d12", light: str = "#ffffff"):
    """返回 QPixmap；qrcode 不可用时返回 None。"""
    if not text:
        return None
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M
    except Exception:  # noqa: BLE001
        return None

    from PyQt6.QtGui import QColor, QImage, QPixmap

    try:
        q = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=1, border=border)
        q.add_data(text)
        q.make(fit=True)
        m = q.get_matrix()
    except Exception as e:  # noqa: BLE001
        print(f"[qr] 生成失败: {e}", flush=True)
        return None

    n = len(m)
    side = n * box
    img = QImage(side, side, QImage.Format.Format_ARGB32)
    img.fill(QColor(light))
    fg = QColor(dark).rgb()
    # 逐模块填色：一次 fillRect 比逐像素快得多，二维码最大也就 60×60 模块
    from PyQt6.QtGui import QPainter

    p = QPainter(img)
    for y, row in enumerate(m):
        for x, on in enumerate(row):
            if on:
                p.fillRect(x * box, y * box, box, box, QColor(fg))
    p.end()
    return QPixmap.fromImage(img)


def save_png(text: str, path: str, box: int = 8) -> bool:
    pm = qr_pixmap(text, box=box)
    if pm is None:
        return False
    path = os.path.abspath(str(path))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    return bool(pm.save(path, "PNG"))