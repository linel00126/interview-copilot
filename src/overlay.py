"""置顶浮层 UI + 屏幕采集排除（对方共享屏幕时看不见本窗口）。

排除原理：SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)，与 Electron 的
`win.setContentProtection(true)` 是同一个 API。Win10 2004+ 支持，对 DXGI Desktop
Duplication 类采集（Zoom / 腾讯会议 / Teams / Discord / OBS 显示器采集）生效。

布局（自上而下）：
    状态行      当前识别到的问题 / 系统状态
    电平条      对方说话的音量，用来确认「设备对不对、对方在不在说」
    上一轮      暗色常驻，接着追问时能回头看
    本轮回答    亮色流式
    输入行      手动输入问题（ASR 听错时的兜底）
    工具条      自动回答开关 / 复制 / 导出 / 资料 / 输出设备
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPen, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import config as C

WDA_NONE = 0x00000000
WDA_MONITOR = 0x00000001
WDA_EXCLUDEFROMCAPTURE = 0x00000011

ERROR_HINTS = {
    5: "ERROR_ACCESS_DENIED：窗口不属于本进程，或没有交互桌面权限",
    8: (
        "ERROR_NOT_ENOUGH_MEMORY：系统此时无法为这个窗口建立采集排除关系。"
        "常见于窗口还没被 DWM 真正合成（刚 show、刚要重建）、远程桌面/投屏会话、"
        "DWM 被关掉（Win7 基本主题 / 某些精简系统），或安全软件挂钩拦了这层调用。"
        "代码每 2 秒会自动重试，通常几秒后自愈"
    ),
    87: "ERROR_INVALID_PARAMETER：模式值不被支持，一般是系统低于 Win10 2004",
    1400: "ERROR_INVALID_WINDOW_HANDLE：HWND 无效，窗口还没创建好或已经销毁",
}

_user32 = None


def _u32():
    global _user32
    if _user32 is None:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.SetWindowDisplayAffinity.restype = wintypes.BOOL
        u.GetWindowDisplayAffinity.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowDisplayAffinity.restype = wintypes.BOOL
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsWindow.restype = wintypes.BOOL
        _user32 = u
    return _user32


def is_window(hwnd: int) -> bool:
    try:
        return bool(_u32().IsWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def set_display_affinity(hwnd: int, mode: int) -> bool:
    try:
        return bool(_u32().SetWindowDisplayAffinity(wintypes.HWND(hwnd), wintypes.DWORD(mode)))
    except Exception:
        return False


def get_display_affinity(hwnd: int) -> int | None:
    val = wintypes.DWORD(0)
    try:
        ok = _u32().GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(val))
    except Exception:
        return None
    return int(val.value) if ok else None


def env_facts() -> dict:
    """采集排除相关的一行环境事实，用于报障。"""
    import sys as _sys

    facts: dict = {}
    try:
        v = _sys.getwindowsversion()
        facts["win"] = f"{v.major}.{v.minor}.{v.build}"
        facts["build"] = int(v.build)
    except Exception:
        facts["win"] = "?"
        facts["build"] = 0
    try:
        dwm = ctypes.WinDLL("dwmapi")
        enabled = wintypes.BOOL()
        dwm.DwmIsCompositionEnabled(ctypes.byref(enabled))
        facts["dwm"] = int(enabled.value)
    except Exception:
        facts["dwm"] = -1
    try:
        u = _u32()
        u.GetSystemMetrics.restype = ctypes.c_int
        facts["rdp"] = int(bool(u.GetSystemMetrics(0x1000)))  # SM_REMOTESESSION
    except Exception:
        facts["rdp"] = -1
    try:
        k32 = ctypes.windll.kernel32
        sid = wintypes.DWORD()
        k32.ProcessIdToSessionId(k32.GetCurrentProcessId(), ctypes.byref(sid))
        facts["session"] = int(sid.value)
        facts["console"] = int(k32.WTSGetActiveConsoleSessionId())
    except Exception:
        facts["session"] = facts["console"] = -1
    return facts


def facts_line(err: int = 0) -> str:
    f = env_facts()
    return (
        f"win={f['win']} dwm={f['dwm']} "
        f"session={f['session']}/{f['console']} rdp={f['rdp']} err={err}"
    )


class LevelBar(QWidget):
    """一根很细的音量条：一眼看出对方到底有没有在说话。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._level = 0.0
        self.setFixedHeight(5)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_level(self, rms: float) -> None:
        # 语音 RMS 常在 0.005~0.2，映射到 0~1 的视觉区间
        self._level = max(0.0, min(1.0, float(rms) / 0.12))
        self.update()

    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(0, 1, w, h - 2, 2, 2)
        if self._level > 0.01:
            color = QColor(0, 184, 148)
            if self._level > 0.85:
                color = QColor(255, 107, 107)
            elif self._level > 0.55:
                color = QColor(253, 203, 110)
            p.setBrush(color)
            p.drawRoundedRect(0, 1, max(2, int(w * self._level)), h - 2, 2, 2)


class Overlay(QWidget):
    # 跨线程投递
    sig_question = pyqtSignal(str)
    sig_delta = pyqtSignal(str)
    sig_status = pyqtSignal(str)
    sig_level = pyqtSignal(float)
    sig_clear = pyqtSignal()
    sig_toggle = pyqtSignal()
    sig_click_through = pyqtSignal()
    sig_panic = pyqtSignal()
    # 用户主动操作
    sig_send_text = pyqtSignal(str)
    sig_auto_toggle = pyqtSignal()
    sig_export = pyqtSignal()
    sig_open_profile = pyqtSignal()
    sig_device_selected = pyqtSignal(str)
    sig_solve_screen = pyqtSignal(str)      # 读屏解题（带一句可选提示）
    sig_lan_page = pyqtSignal()             # 弹「手机扫码看答案」
    sig_stop_gen = pyqtSignal()             # 停止当前生成
    sig_busy = pyqtSignal(bool)             # 是否正在流式生成

    def __init__(self, cfg: dict) -> None:
        super().__init__()
        self.cfg = cfg
        self._drag: QPoint | None = None
        self._excluded_mode: int | None = None
        self._fail_count = 0
        self.last_error = 0
        self._toast_timer: QTimer | None = None
        self._last_round: tuple[str, str] | None = None
        self._cur_question = ""
        self._cur_answer = ""
        self.auto_answer = C.get_bool(cfg, "behavior.auto_answer", True)

        title = C.get_str(cfg, "overlay.title", "System Monitor") or "System Monitor"
        w = C.get_int(cfg, "overlay.width", 620)
        h = C.get_int(cfg, "overlay.height", 500)
        self.font_size = C.get_int(cfg, "overlay.font_size", 14)
        self.click_through = C.get_bool(cfg, "overlay.click_through", False)
        always_top = C.get_bool(cfg, "overlay.always_on_top", True)

        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if always_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        if self.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowOpacity(C.get_float(cfg, "overlay.opacity", 0.93))
        self.resize(w, h)
        self._place(w, h)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(5)

        # ---- 状态行
        self.status = QLabel("启动中…", self)
        self.status.setFont(QFont("Microsoft YaHei UI", max(8, self.font_size - 3)))
        self.status.setStyleSheet("color:#6B7394; background:transparent;")
        self.status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(self.status)

        # ---- 电平条
        self.level = LevelBar(self)
        self.level.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        root.addWidget(self.level)

        # ---- 历史问答（可滚动：往上翻能看到前几问的回答，滚轮/拖动条都行）
        self.keep_previous = C.get_bool(cfg, "overlay.keep_previous", True)
        self.hist_rounds = max(1, C.get_int(cfg, "overlay.history_rounds", 8))
        want = C.get_int(cfg, "overlay.prev_height", 320)
        # 历史小窗最多占窗口高度的 45%，剩下留给「本轮答案」，不至于把新答案挤没
        self._prev_max_h = max(120, min(want, int(h * 0.45)))
        self.history: list[tuple[str, str]] = []
        self.hist = QTextEdit(self)
        self.hist.setReadOnly(True)
        self.hist.setFrameShape(QFrame.Shape.NoFrame)
        self.hist.setFont(QFont("Microsoft YaHei UI", max(8, self.font_size - 2)))
        self.hist.setStyleSheet(
            "QTextEdit{background:transparent;border:none;color:#8B95AE;}"
            "QScrollBar:vertical{background:transparent;width:6px;margin:0;}"
            "QScrollBar::handle:vertical{background:rgba(108,92,231,0.25);border-radius:3px;min-height:18px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
        )
        self.hist.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.hist.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.hist.setMaximumHeight(self._prev_max_h)
        self.hist.setMinimumHeight(0)
        self.hist.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.hist.setVisible(False)
        root.addWidget(self.hist)
        self.hist_sep = QFrame(self)
        self.hist_sep.setFrameShape(QFrame.Shape.HLine)
        self.hist_sep.setFixedHeight(1)
        self.hist_sep.setStyleSheet("background:rgba(108,92,231,0.18);border:none;")
        self.hist_sep.setVisible(False)
        root.addWidget(self.hist_sep)
        self.prev = self.hist          # 兼容：旧代码/测试里还在用 self.prev

        # ---- 本轮问题（对方说的那句，留在屏上；状态条只放连接状态）
        self.qline = QLabel(self)
        self.qline.setTextFormat(Qt.TextFormat.RichText)
        self.qline.setWordWrap(True)
        self.qline.setStyleSheet("background:transparent;")
        self.qline.setFont(QFont("Microsoft YaHei UI", max(9, self.font_size - 1)))
        self.qline.setMaximumHeight(46)
        self.qline.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.qline.setVisible(False)
        root.addWidget(self.qline)

        # ---- 本轮（亮色，流式）
        self.body = QTextEdit(self)
        self.body.setReadOnly(True)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        # 内容超出时必须能看出来：细滚动条按需出现（原来 AlwaysOff，答案长了顶部被裁掉且无提示）
        self.body.setStyleSheet(
            "QTextEdit{background:transparent;border:none;color:#E8ECF4;"
            "selection-background-color:#6C5CE7;}"
            "QScrollBar:vertical{background:transparent;width:6px;margin:2px 0 2px 0;}"
            "QScrollBar::handle:vertical{background:rgba(108,92,231,0.30);"
            "border-radius:3px;min-height:18px;}"
            "QScrollBar::handle:vertical:hover{background:rgba(108,92,231,0.50);}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
        )
        self.body.setFont(QFont("Microsoft YaHei UI", self.font_size))
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.viewport().installEventFilter(self)
        root.addWidget(self.body, 1)

        # ---- 输入行
        small = max(8, self.font_size - 3)
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("输入问题，或留空发送最新一条面试官提问…")
        self.input.setFont(QFont("Microsoft YaHei UI", small + 1))
        self.input.setStyleSheet(
            "QLineEdit{background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.10);"
            "border-radius:8px;padding:4px 10px;color:#E8ECF4;}"
            "QLineEdit:focus{border-color:rgba(108,92,231,0.60);}"
        )
        self.input.returnPressed.connect(self._on_send_clicked)
        row = QHBoxLayout()
        row.setSpacing(5)
        row.addWidget(self.input, 1)
        self.btn_send = self._mkbtn("发送", self._on_send_clicked)
        row.addWidget(self.btn_send)
        root.addLayout(row)

        # ---- 工具条
        tools = QHBoxLayout()
        tools.setSpacing(5)
        self.btn_auto = self._mkbtn(self._auto_label(), self._on_auto_clicked)
        tools.addWidget(self.btn_auto)
        self.btn_stop = self._mkbtn("停止", lambda: self.sig_stop_gen.emit())
        self.btn_stop.setEnabled(False)
        self.btn_stop.setVisible(False)
        tools.addWidget(self.btn_stop)
        tools.addWidget(self._mkbtn("复制", self.copy_current))
        tools.addWidget(self._mkbtn("读屏", lambda: self.sig_solve_screen.emit("")))
        tools.addWidget(self._mkbtn("扫码", lambda: self.sig_lan_page.emit()))
        tools.addWidget(self._mkbtn("导出", lambda: self.sig_export.emit()))
        tools.addWidget(self._mkbtn("资料", lambda: self.sig_open_profile.emit()))
        tools.addStretch(1)
        self.device = QComboBox(self)
        self.device.setFont(QFont("Microsoft YaHei UI", small))
        self.device.setMaxVisibleItems(12)
        self.device.setStyleSheet(
            "QComboBox{background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.10);"
            "border-radius:8px;padding:3px 8px;color:#CDD3E0;}"
            "QComboBox QAbstractItemView{background:#1A1E2E;color:#CDD3E0;selection-background-color:#6C5CE7;}"
        )
        self.device.setFixedWidth(150)
        self.device.addItem("自动选择设备", "")
        self.device.currentIndexChanged.connect(self._on_device_changed)
        tools.addWidget(self.device)
        root.addLayout(tools)

        # 信号 → 槽
        self.sig_question.connect(self._on_question)
        self.sig_delta.connect(self._on_delta)
        self.sig_status.connect(self._on_status)
        self.sig_level.connect(self.level.set_level)
        self.sig_clear.connect(self.clear_all)
        self.sig_toggle.connect(self.toggle_visible)
        self.sig_click_through.connect(self.toggle_click_through)
        self.sig_busy.connect(self._on_busy)

        self._guard = QTimer(self)
        self._guard.setInterval(2000)
        self._guard.timeout.connect(self._reapply_affinity)
        self._guard.start()

    # ---------------------------------------------------------- 小工具
    def _mkbtn(self, text: str, fn) -> QPushButton:
        b = QPushButton(text, self)
        b.setFont(QFont("Microsoft YaHei UI", max(8, self.font_size - 3)))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(
            "QPushButton{background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.10);"
            "border-radius:8px;padding:4px 10px;color:#CDD3E0;font-weight:500;}"
            "QPushButton:hover{background:rgba(108,92,231,0.25);border-color:rgba(108,92,231,0.35);}"
            "QPushButton:pressed{background:rgba(108,92,231,0.40);}"
        )
        b.clicked.connect(fn)
        return b

    def _auto_label(self) -> str:
        return "自动回答·开" if self.auto_answer else "自动回答·关"

    def _on_auto_clicked(self) -> None:
        self.auto_answer = not self.auto_answer
        self.btn_auto.setText(self._auto_label())
        self.flash("自动回答：" + ("开" if self.auto_answer else "关（按 Ctrl+Alt+A 答最新一条）"))
        self.sig_auto_toggle.emit()

    def _on_busy(self, busy: bool) -> None:
        self.btn_stop.setEnabled(bool(busy))
        self.btn_stop.setVisible(bool(busy))
        if busy:
            self.btn_stop.setStyleSheet(
                "QPushButton{background:rgba(255,107,107,0.18);border:1px solid rgba(255,107,107,0.45);"
                "border-radius:8px;padding:4px 10px;color:#FFB4B4;font-weight:600;}"
                "QPushButton:hover{background:rgba(255,107,107,0.32);}"
            )

    def _on_send_clicked(self) -> None:
        text = self.input.text().strip()
        self.sig_send_text.emit(text)
        self.input.clear()

    def _on_device_changed(self, _idx: int) -> None:
        value = self.device.currentData()
        self.sig_device_selected.emit(str(value or ""))
        self.flash("输出设备：" + (self.device.currentText() or "自动"))

    def set_devices(self, names: list[str], current: str = "") -> None:
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("自动选择设备", "")
        for n in names:
            self.device.addItem(n, n)
        idx = 0
        if current:
            i = self.device.findData(current)
            if i >= 0:
                idx = i
        self.device.setCurrentIndex(idx)
        self.device.blockSignals(False)

    def flash(self, text: str) -> None:
        self.status.setText(text)
        if self._toast_timer:
            self._toast_timer.stop()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self._on_status(self._status_backup))
        self._status_backup = text
        self._toast_timer.start(1800)

    def current_answer(self) -> str:
        return self._cur_answer.strip()

    def copy_current(self) -> None:
        text = self.current_answer()
        if not text:
            self.flash("还没有可复制的回答")
            return
        try:
            QApplication.clipboard().setText(text)
            self.flash("回答已复制")
        except Exception:
            self.flash("复制失败")

    # ---------------------------------------------------------- 位置
    def _place(self, w: int, h: int) -> None:
        x = C.get(self.cfg, "overlay.x")
        y = C.get(self.cfg, "overlay.y")
        if isinstance(x, int) and isinstance(y, int):
            self.move(x, y)
            return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(geo.right() - w - 40, geo.bottom() - h - 60)

    # ---------------------------------------------------------- 采集排除
    def showEvent(self, ev) -> None:  # noqa: N802
        super().showEvent(ev)
        for ms in (0, 60, 250, 900, 2000):
            QTimer.singleShot(ms, self._apply_affinity)

    def _apply_affinity(self) -> None:
        hwnd = int(self.winId())
        if not hwnd or not is_window(hwnd):
            return
        err = 0
        for mode in (WDA_EXCLUDEFROMCAPTURE, WDA_MONITOR):
            if set_display_affinity(hwnd, mode):
                recovered = self._excluded_mode is None and self._fail_count > 0
                self._excluded_mode = mode
                self._fail_count = 0
                self.last_error = 0
                if mode == WDA_MONITOR:
                    self.sig_status.emit("采集排除降级为 WDA_MONITOR（抓屏显示黑块）")
                elif recovered:
                    print("[exclusion] 已恢复 EXCLUDEFROMCAPTURE（之前的失败是暂态）", flush=True)
                    self.sig_status.emit("采集排除已恢复：EXCLUDEFROMCAPTURE")
                return
            err = ctypes.get_last_error()

        self._excluded_mode = None
        self.last_error = err
        self._fail_count += 1
        hint = ERROR_HINTS.get(err, "")
        if self._fail_count == 1 or self._fail_count % 15 == 1:
            print(
                f"[exclusion] 失败 err={err} {hint}（第 {self._fail_count} 次，2s 后继续重试）",
                flush=True,
            )
            print(f"[exclusion] 报障一行：{facts_line(err)}", flush=True)
            if self._fail_count == 1:
                self.sig_status.emit(f"采集排除未生效 err={err}，正在自动重试")

    def _reapply_affinity(self) -> None:
        if not self.isVisible():
            return
        hwnd = int(self.winId())
        if not hwnd:
            return
        if self._excluded_mode is None:
            self._apply_affinity()
            return
        want = WDA_EXCLUDEFROMCAPTURE if self._excluded_mode != WDA_MONITOR else WDA_MONITOR
        if get_display_affinity(hwnd) != want:
            self._apply_affinity()

    def affinity_state(self) -> str:
        m = get_display_affinity(int(self.winId()))
        return {
            WDA_EXCLUDEFROMCAPTURE: "EXCLUDEFROMCAPTURE",
            WDA_MONITOR: "MONITOR",
            WDA_NONE: "NONE",
            None: "UNKNOWN",
        }.get(m, f"0x{m:x}" if m is not None else "UNKNOWN")

    # ---------------------------------------------------------- 绘制
    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        p.setBrush(QColor(13, 15, 20, 238))
        p.setPen(QPen(QColor(108, 92, 231, 60), 1))
        p.drawRoundedRect(rect, 14, 14)

    # ---------------------------------------------------------- 交互
    def eventFilter(self, obj, ev):  # noqa: N802
        etype = ev.type()
        if obj is self.body.viewport() or obj is self.prev.viewport():
            if etype == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
                return True
            if etype == QEvent.Type.MouseMove and self._drag is not None:
                self.move(ev.globalPosition().toPoint() - self._drag)
                return True
            if etype == QEvent.Type.MouseButtonRelease:
                self._drag = None
                return True
            if etype == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.RightButton:
                self._context_menu(ev.globalPosition().toPoint())
                return True
        return super().eventFilter(obj, ev)

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif ev.button() == Qt.MouseButton.RightButton:
            self._context_menu(ev.globalPosition().toPoint())

    def mouseMoveEvent(self, ev) -> None:  # noqa: N802
        if self._drag is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, ev) -> None:  # noqa: N802
        self._drag = None

    def _context_menu(self, pos: QPoint) -> None:
        m = QMenu(self)
        m.addAction("复制当前回答", lambda: self.copy_current())
        if self.btn_stop.isEnabled():
            m.addAction("停止当前生成", lambda: self.sig_stop_gen.emit())
        m.addAction("读屏解题", lambda: self.sig_solve_screen.emit(""))
        m.addAction("手机看答案（扫码）", lambda: self.sig_lan_page.emit())
        m.addSeparator()
        m.addAction("隐藏浮层", lambda: self.toggle_visible())
        m.addAction("清屏", lambda: self.clear_all())
        m.addAction("隐藏历史" if self.hist.isVisible() else "显示历史", self._toggle_history)
        m.addAction("切换鼠标穿透", lambda: self.toggle_click_through())
        m.addSeparator()
        m.addAction("退出", lambda: self.sig_panic.emit())
        m.exec(pos)

    # ---------------------------------------------------------- 行为
    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            QTimer.singleShot(0, self._apply_affinity)

    def toggle_click_through(self) -> None:
        self.click_through = not self.click_through
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, self.click_through)
        self.show()
        QTimer.singleShot(0, self._apply_affinity)
        self.flash("鼠标穿透：" + ("开（热键控制）" if self.click_through else "关"))

    def clear_all(self) -> None:
        self.body.clear()
        self.history.clear()
        self.hist.clear()
        self.hist.setVisible(False)
        self.hist_sep.setVisible(False)
        self.qline.clear()
        self.qline.setVisible(False)
        self._last_round = None
        self._cur_question = ""
        self._cur_answer = ""
        self._on_status("已清屏")

    def _render_history(self) -> None:
        """把前几轮问答渲染进可滚动的小窗；用户往上翻时不把他拽回底部。"""
        if not self.keep_previous or not self.history:
            self.hist.clear()
            self.hist.setVisible(False)
            self.hist_sep.setVisible(False)
            return
        bar = self.hist.verticalScrollBar()
        at_bottom = (not self.hist.isVisible()) or bar.value() >= bar.maximum() - 4
        keep = bar.value()
        rows = self.history[-self.hist_rounds :]
        first = len(self.history) - len(rows) + 1
        small = max(8, self.font_size - 3)
        chunks = []
        for n, (q, a) in enumerate(rows, start=first):
            # 问题行是索引，太长反而占地方；回答一律完整显示（小窗自带滚动条）
            head = (q or "").strip().replace("\n", " ")
            if len(head) > 120:
                head = head[:120] + "…"
            body_text = (a or "").strip()
            if not body_text:
                continue
            chunks.append(
                f'<div style="color:#6E7A8A;font-size:{small}pt;margin-top:5px">'
                f"#{n} · {self._escape(head)}</div>"
                f'<div style="color:#98A2B3">{self._escape(body_text)}</div>'
            )
        self.hist.setHtml("".join(chunks))
        self.hist.setVisible(True)
        self.hist_sep.setVisible(True)
        QTimer.singleShot(0, lambda: self._fit_history(at_bottom, keep))

    def _fit_history(self, at_bottom: bool, keep: int) -> None:
        """高度跟着内容走，最多 prev_height；滚动位置按用户是否停在底部决定。"""
        try:
            doc = self.hist.document()
            doc.setTextWidth(max(80, self.hist.viewport().width()))
            need = int(doc.size().height()) + 10
            self.hist.setFixedHeight(max(26, min(self._prev_max_h, need)))
            bar = self.hist.verticalScrollBar()
            if at_bottom:                      # 新答案进来时停在最新一条，而不是最旧一条
                pin = self.hist.verticalScrollBar()
                pin.setValue(pin.maximum())
                QTimer.singleShot(0, lambda: pin.setValue(pin.maximum()))
            bar.setValue(bar.maximum() if at_bottom else min(keep, bar.maximum()))
        except RuntimeError:
            pass

    def _toggle_history(self) -> None:
        self.keep_previous = not self.hist.isVisible()
        self._render_history()

    def _render_prev(self) -> None:      # 旧名保留
        self._render_history()

    @staticmethod
    def _escape(text: str) -> str:
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\n", "<br>")
        )

    def _on_question(self, text: str) -> None:
        if self._cur_answer.strip():
            self._last_round = (self._cur_question, self._cur_answer)
            self.history.append((self._cur_question, self._cur_answer))
            if len(self.history) > max(8, self.hist_rounds * 3):
                del self.history[: len(self.history) - max(8, self.hist_rounds * 3)]
            self._render_history()
        self._cur_question = text
        self._cur_answer = ""
        self.body.clear()
        self._render_prev()
        # 问题单独一行留着：状态条会被「就绪 / 重连」之类覆盖，问题不能被覆盖掉
        head = text.strip()
        shown = head if len(head) <= 120 else head[:120] + "…"
        self.qline.setText(
            f'<span style="color:#A29BFE">对方</span>'
            f'<span style="color:#CDD3E0">　{self._escape(shown)}</span>'
        )
        self.qline.setToolTip(head)
        self.qline.setVisible(bool(head))
        self._on_status("作答中…")

    def _on_delta(self, piece: str) -> None:
        self._cur_answer += piece
        bar = self.body.verticalScrollBar()
        # 只有在底部时才自动跟随：用户往上翻看前面内容时，别把他拽回来
        at_bottom = bar.value() >= bar.maximum() - 4
        before = bar.value()
        # 用"游离光标"追加，避免 setTextCursor 触发 ensureCursorVisible 把视图拽到底部
        cur = QTextCursor(self.body.document())
        cur.movePosition(QTextCursor.MoveOperation.End)
        cur.insertText(piece)
        bar.setValue(bar.maximum() if at_bottom else before)

    def _on_status(self, text: str) -> None:
        if len(text) > 120:
            text = text[:120] + "…"
        self._status_backup = text
        self.status.setText(text)
