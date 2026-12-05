"""主界面：无边框深色 UI —— 重新设计。

设计取向：温暖的深色调 + 柔和的紫蓝渐变高光 ——
  · 左侧导航用圆润的 pill 高亮 + 自绘图标，更轻盈
  · 卡片用微妙的渐变边框 + 更大圆角，呼吸感更强
  · 主色调从冷蓝转为紫蓝渐变，视觉更高级
  · 按钮全部带渐变、更圆润
  · 间距更开，留白更多，不拥挤
"""
from __future__ import annotations

import time
from pathlib import Path

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QLinearGradient, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QStackedWidget,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import config as C
from ..logsetup import LOGFILE
from ..profile import PROFILE_DIR, extract_text
from .theme import (
    ACCENT_L,
    BAD,
    BG,
    MUTED,
    OK,
    WARN,
    DropTextEdit,
    FlowStrip,
    IconNav,
    PulseButton,
    ReadinessRow,
    Sparkline,
    TitleBar,
    btn as _btn,
    card as _card,
    label as _label,
    scaled_qss as _scaled_qss,
)


class MainWindow(QWidget):
    sig_start = pyqtSignal()
    sig_stop = pyqtSignal()
    sig_open_overlay = pyqtSignal()
    sig_export = pyqtSignal()
    sig_save_profile = pyqtSignal()
    sig_save_settings = pyqtSignal(dict)
    sig_device = pyqtSignal(str)
    sig_import_note = pyqtSignal(str)
    sig_delete_note = pyqtSignal(str)
    sig_diagnose = pyqtSignal()
    sig_open_folder = pyqtSignal(str)
    sig_close = pyqtSignal()
    sig_minimize = pyqtSignal()
    sig_jump = pyqtSignal(int)
    sig_selftest = pyqtSignal(str)
    sig_scale = pyqtSignal(int)
    sig_test_asr = pyqtSignal()

    def __init__(self, cfg: dict) -> None:
        super().__init__()
        self.cfg = cfg
        self._records: dict[str, str] = {}
        self._t0 = 0.0
        self.scale = max(80, min(160, C.get_int(cfg, "ui.scale", 100)))
        self.setObjectName("Root")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setStyleSheet(_scaled_qss(self.scale))
        self.resize(*self._fit(int(1120 * self.scale / 100), int(780 * self.scale / 100)))
        self.setMinimumSize(820, 560)
        self.setWindowTitle("interview-copilot")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.titlebar = TitleBar(self)
        outer.addWidget(self.titlebar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        body.addWidget(self._build_pages(), 1)
        outer.addLayout(body, 1)

        grip = QHBoxLayout()
        grip.setContentsMargins(0, 0, 2, 2)
        grip.addStretch(1)
        grip.addWidget(QSizeGrip(self))
        outer.addLayout(grip)

        # 会话计时器
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)

        self._center()

    def _fit(self, w: int, h: int) -> tuple[int, int]:
        scr = QGuiApplication.primaryScreen()
        if scr is None:
            return w, h
        area = scr.availableGeometry()
        max_w = max(820, area.width() - 24)
        max_h = max(560, area.height() - 24)
        return max(820, min(w, max_w)), max(560, min(h, max_h))

    def _center(self) -> None:
        scr = QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - self.width() // 2, scr.center().y() - self.height() // 2)

    # ---------------------------------------------------------- 侧栏
    def _build_sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 18, 12, 14)
        lay.setSpacing(2)

        brand = QWidget()
        bl = QVBoxLayout(brand)
        bl.setContentsMargins(10, 6, 10, 16)
        bl.setSpacing(3)
        name = _label("面试副驾")
        name.setStyleSheet(f"font-size:16px; font-weight:700; letter-spacing:0.6px; color:{ACCENT_L};")
        bl.addWidget(name)
        bl.addWidget(_label("本地识别 · 屏幕采集不可见", "Muted"))
        lay.addWidget(brand)

        # 分隔线
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background: rgba(255,255,255,0.05);")
        lay.addWidget(sep)
        lay.addSpacing(8)

        self.navs: list[IconNav] = []
        for i, text in enumerate(("开始面试", "我的资料", "面试记录", "设置", "运行日志")):
            nav = IconNav(i, text)
            nav.clicked.connect(self.goto)
            lay.addWidget(nav)
            self.navs.append(nav)
        self.navs[0].set_active(True)

        lay.addStretch(1)

        # 底部状态区
        status_frame = QFrame()
        status_frame.setStyleSheet(
            "QFrame { background: rgba(255,255,255,0.03); border-radius: 10px; }"
        )
        sl = QVBoxLayout(status_frame)
        sl.setContentsMargins(12, 10, 12, 10)
        sl.setSpacing(4)
        self.side_state = _label("● 未开始", "Muted")
        sl.addWidget(self.side_state)
        self.side_hotkey = _label("Ctrl+Alt+H 显隐浮层", "Muted")
        sl.addWidget(self.side_hotkey)
        lay.addWidget(status_frame)
        return side

    def _build_pages(self) -> QWidget:
        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_start())
        self.stack.addWidget(self._page_profile())
        self.stack.addWidget(self._page_records())
        self.stack.addWidget(self._page_settings())
        self.stack.addWidget(self._page_log())
        return self.stack

    def goto(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, n in enumerate(self.navs):
            n.set_active(i == index)

    # ---------------------------------------------------------- 页 1：开始
    def _page_start(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(16)

        head = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(_label("开始一场面试", "H1"))
        sub = _label("对方的声音进来 → 断句 → 识别 → 出答案，全程本机；浮层在共享屏幕里看不到。", "Muted")
        sub.setWordWrap(True)
        col.addWidget(sub)
        head.addLayout(col)
        head.addStretch(1)
        self.clock = _label("00:00")
        self.clock.setStyleSheet("font-size:28px; font-weight:700; color:#2A3242;")
        head.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(head)

        # 会话实时条
        self.session_bar = QFrame()
        self.session_bar.setObjectName("CardHi")
        sb = QHBoxLayout(self.session_bar)
        sb.setContentsMargins(20, 12, 20, 12)
        sb.setSpacing(22)
        for title, attr in (("已答", "stat_q"), ("首字", "stat_ttft"), ("平均", "stat_avg")):
            box = QVBoxLayout()
            box.setSpacing(1)
            v = _label("—")
            v.setStyleSheet("font-size:18px; font-weight:700;")
            setattr(self, attr, v)
            box.addWidget(v)
            box.addWidget(_label(title, "Muted"))
            sb.addLayout(box)
        self.spark = Sparkline()
        sb.addWidget(self.spark, 1)
        self.session_bar.setVisible(False)
        lay.addWidget(self.session_bar)

        # 准备度
        ready_card, rl = _card("开播检查", "缺什么点哪一行，直接跳到对应页面。")
        self.rows: dict[str, ReadinessRow] = {}
        for key, title in (
            ("device", "输出设备"),
            ("asr", "识别模型"),
            ("key", "大模型密钥"),
            ("profile", "简历 / 面经"),
            ("lan", "手机答案页"),
            ("vision", "读屏解题"),
        ):
            row = ReadinessRow(title)
            row.clicked.connect(lambda k=key: self._jump_for(k))
            rl.addWidget(row)
            self.rows[key] = row
        lay.addWidget(ready_card)

        row2 = QHBoxLayout()
        row2.setSpacing(12)
        self.btn_start = PulseButton("开始面试")
        self.btn_start.setObjectName("Primary")
        self.btn_start.setMinimumHeight(54)
        self.btn_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start.clicked.connect(self._on_start)
        row2.addWidget(self.btn_start, 3)

        self.btn_overlay = _btn("显示 / 隐藏浮层", "Ghost")
        self.btn_overlay.setMinimumHeight(54)
        self.btn_overlay.clicked.connect(lambda: self.sig_open_overlay.emit())
        row2.addWidget(self.btn_overlay, 1)
        lay.addLayout(row2)

        lay.addStretch(1)
        self.flow = FlowStrip()
        lay.addWidget(self.flow)
        lay.addStretch(1)

        # 快捷键 + 自检
        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        hk_card, hl = _card("热键", "")
        self.hotkey_label = _label(
            "A 答最新　V 复制　1~4 重答　S 读屏　Q 扫码　H 显隐　C 清屏　R 清上文　T 穿透　X 退出",
            "Muted",
        )
        self.hotkey_label.setWordWrap(True)
        hl.addWidget(self.hotkey_label)
        bottom.addWidget(hk_card, 3)

        st_card, sl = _card("面试前自检", "各跑一次，几秒出结果。")
        srow = QHBoxLayout()
        srow.setSpacing(8)
        for name, key in (("录音", "audio"), ("识别", "asr"), ("浮层", "overlay")):
            b = _btn(name)
            b.setObjectName("Ghost")
            b.clicked.connect(lambda _c=False, k=key: self.sig_selftest.emit(k))
            srow.addWidget(b)
        sl.addLayout(srow)
        bottom.addWidget(st_card, 2)
        lay.addLayout(bottom)
        return page

    def _jump_for(self, key: str) -> None:
        self.sig_jump.emit(
            {"device": 3, "asr": 3, "key": 3, "profile": 1,
             "lan": 3, "vision": 3}.get(key, 0)
        )

    def _on_start(self) -> None:
        self.sig_stop.emit() if self.btn_start.text() == "结束面试" else self.sig_start.emit()

    def set_readiness(self, items: dict[str, tuple[str, bool | None, str]]) -> None:
        for key, (text, ok, action) in items.items():
            row = self.rows.get(key)
            if row:
                row.set(text, ok, action)

    def set_running(self, running: bool) -> None:
        self.btn_start.setText("结束面试" if running else "开始面试")
        self.btn_start.setObjectName("Danger" if running else "Primary")
        self.btn_start.style().unpolish(self.btn_start)
        self.btn_start.style().polish(self.btn_start)
        self.btn_start.set_pulsing(running)
        self.titlebar.state.setText("进行中" if running else "待命")
        self.side_state.setText("● 采集中" if running else "● 未开始")
        self.side_state.setStyleSheet(f"color:{OK if running else MUTED}; font-size:12px;")
        self.session_bar.setVisible(running)
        if running:
            self._t0 = time.time()
            self.spark.clear()
            self.stat_q.setText("0")
            self.stat_ttft.setText("—")
            self.stat_avg.setText("—")
            self._tick.start()
        else:
            self._tick.stop()
            self.clock.setText("00:00")
            self.clock.setStyleSheet("font-size:28px; font-weight:700; color:#2A3242;")

    def _on_tick(self) -> None:
        if not self._t0:
            return
        sec = int(time.time() - self._t0)
        self.clock.setText(f"{sec // 60:02d}:{sec % 60:02d}")
        self.clock.setStyleSheet(f"font-size:28px; font-weight:700; color:{ACCENT_L};")

    def session_stats(self, answered: int, ttft_last: float, ttft_avg: float) -> None:
        if not self.session_bar.isVisible():
            return
        self.stat_q.setText(str(answered))
        self.stat_ttft.setText(f"{ttft_last:.1f}s" if ttft_last else "—")
        self.stat_avg.setText(f"{ttft_avg:.1f}s" if ttft_avg else "—")
        if ttft_last:
            self.spark.push(ttft_last)

    # ---------------------------------------------------------- 页 2：资料
    def _page_profile(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.addWidget(_label("我的资料", "H1"))
        head.addStretch(1)
        open_btn = _btn("打开资料目录")
        open_btn.clicked.connect(lambda: self.sig_open_folder.emit(str(PROFILE_DIR)))
        head.addWidget(open_btn)
        save = _btn("保存并重载", "Primary")
        save.clicked.connect(lambda: self.sig_save_profile.emit())
        head.addWidget(save)
        lay.addLayout(head)

        lay.addWidget(_label("简历 · 进 system 提示词，答案会贴着你的真实经历", "Muted"))
        self.resume_edit = DropTextEdit()
        self.resume_edit.setPlaceholderText(
            "把 PDF / DOCX 直接拖进来，或点下面「导入简历文件」，也可以 Ctrl+V 粘文字…")
        self.resume_edit.setMinimumHeight(140)
        self.resume_edit.fileDropped.connect(self._load_resume_file)
        self.resume_edit.textChanged.connect(self._update_resume_meta)
        lay.addWidget(self.resume_edit, 3)

        r1 = QHBoxLayout()
        b = _btn("导入简历文件", "Ghost")
        b.clicked.connect(lambda: self._import_text("resume"))
        r1.addWidget(b)
        self.resume_meta = _label("简历：0 字（还没导入）", "Muted")
        r1.addWidget(self.resume_meta)
        r1.addStretch(1)
        lay.addLayout(r1)

        lay.addWidget(_label("岗位 JD · 可选", "Muted"))
        self.jd_edit = QTextEdit()
        self.jd_edit.setPlaceholderText("粘贴 JD，答案会更贴合岗位要求…")
        self.jd_edit.setFixedHeight(80)
        lay.addWidget(self.jd_edit)

        lay.addWidget(_label("回答风格 · 可选，会覆盖默认字数要求", "Muted"))
        self.style_edit = QLineEdit()
        self.style_edit.setPlaceholderText("例如：口语化、先给结论、控制在 150 字内")
        lay.addWidget(self.style_edit)

        notes_card, nl = _card("面经 / 参考答案", "按题检索后只注入最相关的几条，不会整库塞进提示词。")
        self.notes_list = QListWidget()
        self.notes_list.setFixedHeight(110)
        nl.addWidget(self.notes_list)
        nrow = QHBoxLayout()
        add = _btn("导入面经文件", "Ghost")
        add.clicked.connect(self._add_note)
        nrow.addWidget(add)
        dele = _btn("删除选中")
        dele.clicked.connect(self._del_note)
        nrow.addWidget(dele)
        self.notes_count = _label("", "Muted")
        nrow.addWidget(self.notes_count)
        nrow.addStretch(1)
        nl.addLayout(nrow)
        lay.addWidget(notes_card)
        lay.addStretch(1)

        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setWidget(inner)
        return page

    def _update_resume_meta(self) -> None:
        n = len(self.resume_edit.toPlainText().strip())
        if n:
            self.resume_meta.setText(f"简历：{n} 字（已进入提示词）")
        else:
            self.resume_meta.setText("简历：0 字（还没导入）")

    def _load_resume_file(self, path: str) -> bool:
        src = Path(path)
        if not src or not src.is_file():
            return False
        suffix = src.suffix.lower()
        if suffix in (".doc", ".wps", ".rtf", ".pages"):
            QMessageBox.warning(
                self, "这个格式读不了",
                f"{src.name}\n\n老版 Word（.doc）和 WPS（.wps）读不出文字。\n"
                "用 Word 打开它 → 另存为 .docx → 再拖进来；\n"
                "或者直接 Ctrl+A 全选、Ctrl+C 复制，粘进这个框里。")
            return False
        try:
            text = extract_text(src)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "解析失败", f"{src.name}\n\n{e}")
            return False
        text = (text or "").strip()
        if len(text) < 20:
            QMessageBox.warning(
                self, "这份文件没有文字层",
                f"{src.name} 里提取到 {len(text)} 个字。\n\n"
                "常见原因：这是扫描件 / 图片版 PDF，或者内容全是图片和表格。\n"
                "换一份 Word（.docx），或者直接复制粘贴文字进来。")
            return False
        self.resume_edit.setPlainText(text)
        self._update_resume_meta()
        self.flash_status(f"已导入 {src.name} · {len(text)} 字 · 已自动保存")
        self.sig_save_profile.emit()
        return True

    def _import_text(self, stem: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", "",
            "文档 (*.pdf *.docx *.doc *.txt *.md *.rtf);;所有文件 (*.*)")
        if not path:
            return
        if stem == "resume":
            self._load_resume_file(path)
            return
        try:
            text = extract_text(Path(path))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "解析失败", str(e))
            return
        self.jd_edit.setPlainText(text)
        self.flash_status(f"已导入 {Path(path).name} · 点「保存并重载」生效")

    def _add_note(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择面经文件", "", "文档 (*.pdf *.docx *.txt *.md)")
        if path:
            self.sig_import_note.emit(path)

    def _del_note(self) -> None:
        item = self.notes_list.currentItem()
        if item:
            self.sig_delete_note.emit(item.text())

    def load_profile_view(self, resume: str, jd: str, style: str, notes: list[str]) -> None:
        self.resume_edit.setPlainText(resume)
        self._update_resume_meta()
        self.jd_edit.setPlainText(jd)
        self.style_edit.setText(style)
        self.set_notes(notes)

    def set_notes(self, notes: list[str]) -> None:
        keep = self.notes_list.currentItem().text() if self.notes_list.currentItem() else ""
        self.notes_list.clear()
        for n in notes:
            self.notes_list.addItem(QListWidgetItem(n))
        self.notes_count.setText(f"{len(notes)} 份")
        if keep:
            for i in range(self.notes_list.count()):
                if self.notes_list.item(i).text() == keep:
                    self.notes_list.setCurrentRow(i)
                    break

    # ---------------------------------------------------------- 页 3：记录
    def _page_records(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(14)

        head = QHBoxLayout()
        head.addWidget(_label("面试记录", "H1"))
        head.addStretch(1)
        exp = _btn("导出全部 TXT", "Primary")
        exp.clicked.connect(lambda: self.sig_export.emit())
        head.addWidget(exp)
        lay.addLayout(head)
        self.rec_summary = _label("", "Muted")
        lay.addWidget(self.rec_summary)

        split = QHBoxLayout()
        split.setSpacing(14)
        self.rec_list = QListWidget()
        self.rec_list.setFixedWidth(300)
        self.rec_list.currentTextChanged.connect(self._preview_record)
        split.addWidget(self.rec_list)
        self.rec_preview = QTextEdit()
        self.rec_preview.setReadOnly(True)
        self.rec_preview.setPlaceholderText("左边选一场，这里看全文；答完一题就会自动落盘。")
        split.addWidget(self.rec_preview, 1)
        lay.addLayout(split, 1)
        return page

    def load_records(self, rows: list[tuple[str, str]]) -> None:
        self._records = dict(rows)
        self.rec_list.clear()
        total = 0
        for title, text in rows:
            self.rec_list.addItem(QListWidgetItem(title))
            total += text.count("问：")
        if rows:
            self.rec_list.setCurrentRow(0)
            self.rec_summary.setText(f"共 {len(rows)} 场 · {total} 个问答 · 存在 records/ 目录")
        else:
            self.rec_summary.setText("还没有记录。开始一场面试后，每答完一题就会自动保存。")

    def _preview_record(self, title: str) -> None:
        self.rec_preview.setPlainText(self._records.get(title, ""))

    # ---------------------------------------------------------- 页 4：设置
    def _page_settings(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(14)
        lay.addWidget(_label("设置", "H1"))

        llm_card, cl = _card(
            "大模型",
            "OpenAI 兼容接口：DeepSeek、中转站、自建 one-api 都行，地址和模型名照平台文档填。"
            "Key 填在下面，保存后写进本机 .env（明文，只在这台电脑上）。",
        )
        g = QHBoxLayout()
        self.base_edit = QLineEdit()
        self.base_edit.setPlaceholderText("Base URL，例如 https://api.deepseek.com/v1")
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("模型，例如 deepseek-chat")
        g.addWidget(self.base_edit, 2)
        g.addWidget(self.model_edit, 1)
        cl.addLayout(g)
        krow = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("API Key（sk-…）· 留空表示不改")
        krow.addWidget(_label("Key", "Muted"))
        krow.addWidget(self.key_edit, 1)
        cl.addLayout(krow)
        self.key_state = _label("", "Muted")
        cl.addWidget(self.key_state)
        lay.addWidget(llm_card)

        asr_card, al = _card(
            "识别",
            "默认走云端转写，中文口语比本地 whisper 准得多。地址可以填国内中转平台，"
            "模型名照平台文档填（阿里百炼填 qwen3-asr-flash，它会自动走 chat 通道）；"
            "系统里已经有对应的 API Key 时会自动认，不用再输。"
            "云端出错自动退回本地，不会中途哑掉。",
        )
        try:
            from ..asr import CLOUD_MODELS as _CLOUD_MODELS
        except Exception:  # noqa: BLE001
            _CLOUD_MODELS = (
                "gpt-4o-mini-transcribe",
                "gpt-4o-transcribe",
                "whisper-1",
                "qwen3-asr-flash",
            )
        srow0 = QHBoxLayout()
        self.asr_src = QComboBox()
        self.asr_src.addItem("自动（填了 Key 就用云端）", "auto")
        self.asr_src.addItem("只用本地（离线免费）", "local")
        self.asr_src.addItem("只用云端（更准）", "cloud")
        self.asr_cloud_model = QComboBox()
        self.asr_cloud_model.setEditable(True)
        self.asr_cloud_model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.asr_cloud_model.addItems(list(_CLOUD_MODELS))
        self.asr_cloud_model.setToolTip(
            "可以随便输入：中转平台的模型名、whisper-1、qwen3-asr-flash、"
            "FunAudioLLM/SenseVoiceSmall 都行；qwen 系列会自动走 chat 通道"
        )
        srow0.addWidget(_label("来源", "Muted"))
        srow0.addWidget(self.asr_src)
        srow0.addSpacing(12)
        srow0.addWidget(_label("云端模型", "Muted"))
        srow0.addWidget(self.asr_cloud_model, 1)
        al.addLayout(srow0)

        srow1 = QHBoxLayout()
        self.asr_cloud_base = QLineEdit()
        self.asr_cloud_base.setPlaceholderText("Base URL，例如 https://api.openai.com/v1（走中转就改这里）")
        srow1.addWidget(_label("地址", "Muted"))
        srow1.addWidget(self.asr_cloud_base, 1)
        al.addLayout(srow1)
        self.asr_base_hint = _label(
            "中转平台：地址填平台给的 …/v1，模型名照它的文档写。阿里百炼用 "
            "https://dashscope.aliyuncs.com/compatible-mode/v1 + qwen3-asr-flash"
            "（它走 chat 通道，会自动认，约 0.8 元/小时）。网关不认 language/prompt 这类参数时，"
            "会自动只发 file+model 再试一次，不用你改配置。",
            "Muted",
        )
        self.asr_base_hint.setWordWrap(True)
        al.addWidget(self.asr_base_hint)

        srow2 = QHBoxLayout()
        self.asr_key = QLineEdit()
        self.asr_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.asr_key.setPlaceholderText("API Key（sk-…）· 留空表示不改")
        self.asr_test = QPushButton("测一下")
        self.asr_test.setMinimumWidth(90)
        self.asr_test.clicked.connect(self.sig_test_asr.emit)
        srow2.addWidget(_label("Key", "Muted"))
        srow2.addWidget(self.asr_key, 1)
        srow2.addWidget(self.asr_test)
        al.addLayout(srow2)

        self.asr_state = _label("", "Muted")
        self.asr_state.setWordWrap(True)
        al.addWidget(self.asr_state)

        arow = QHBoxLayout()
        self.asr_model = QComboBox()
        self.asr_model.addItems(["tiny", "base", "small", "medium", "large-v3"])
        self.device_combo = QComboBox()
        self.device_combo.addItem("自动选择设备", "")
        arow.addWidget(_label("模型", "Muted"))
        arow.addWidget(self.asr_model)
        arow.addSpacing(12)
        arow.addWidget(_label("输出设备", "Muted"))
        arow.addWidget(self.device_combo, 1)
        al.addLayout(arow)
        self.device_combo.currentIndexChanged.connect(
            lambda _i: self.sig_device.emit(str(self.device_combo.currentData() or ""))
        )
        lay.addWidget(asr_card)

        # ---- 读屏 / 手机 / 剪贴板
        ext_card, el = _card(
            "读屏 · 手机看答案 · 剪贴板",
            "读屏用多模态模型解题；手机答案页走局域网，浮层可以完全隐藏；剪贴板一复制就作答。",
        )
        vrow = QHBoxLayout()
        self.vision_model = QLineEdit()
        self.vision_model.setPlaceholderText("视觉模型，例如 deepseek-flash")
        self.vision_mode = QComboBox()
        for label, val in (("全部屏幕", "all"), ("主屏幕", "primary"), ("鼠标所在屏", "cursor")):
            self.vision_mode.addItem(label, val)
        self.vision_effort = QComboBox()
        for label, val in (("快（minimal）", "minimal"), ("中（low）", "low"),
                           ("深（high）", "high"), ("最深（max）", "max"), ("服务端默认", "")):
            self.vision_effort.addItem(label, val)
        vrow.addWidget(_label("读屏模型", "Muted"))
        vrow.addWidget(self.vision_model, 2)
        vrow.addSpacing(8)
        vrow.addWidget(_label("截图范围", "Muted"))
        vrow.addWidget(self.vision_mode)
        vrow.addSpacing(8)
        vrow.addWidget(_label("思考强度", "Muted"))
        vrow.addWidget(self.vision_effort, 1)
        el.addLayout(vrow)

        lrow = QHBoxLayout()
        self.lan_port = QSpinBox()
        self.lan_port.setRange(1024, 65535)
        self.lan_port.setSingleStep(1)
        self.lan_on = QCheckBox("开始面试时自动开手机答案页")
        self.clip_on = QCheckBox("监听剪贴板（复制一段题就自动作答）")
        lrow.addWidget(_label("手机页端口", "Muted"))
        lrow.addWidget(self.lan_port)
        lrow.addSpacing(14)
        lrow.addWidget(self.lan_on)
        lrow.addSpacing(14)
        lrow.addWidget(self.clip_on)
        lrow.addStretch(1)
        el.addLayout(lrow)
        lay.addWidget(ext_card)

        ui_card, ul = _card("界面", "屏幕小或者看得吃力就放大一点。")
        urow = QHBoxLayout()
        for pct in (90, 100, 115, 130):
            b = _btn(f"{pct}%")
            b.setObjectName("Ghost")
            b.clicked.connect(lambda _c=False, p=pct: self.sig_scale.emit(p))
            urow.addWidget(b)
        urow.addStretch(1)
        ul.addLayout(urow)
        lay.addWidget(ui_card)

        priv_card, pl = _card("隐私与采集排除", "浮层用 WDA_EXCLUDEFROMCAPTURE，在对方共享屏幕里不可见。")
        prow = QHBoxLayout()
        self.excl_state = _label("——", "Muted")
        prow.addWidget(self.excl_state)
        prow.addStretch(1)
        diag = _btn("运行诊断", "Ghost")
        diag.clicked.connect(lambda: self.sig_diagnose.emit())
        prow.addWidget(diag)
        pl.addLayout(prow)
        lay.addWidget(priv_card)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save = _btn("保存设置", "Primary")
        save.clicked.connect(self._collect_settings)
        save_row.addWidget(save)
        lay.addLayout(save_row)
        lay.addStretch(1)

        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setWidget(inner)
        return page

    def _collect_settings(self) -> None:
        self.sig_save_settings.emit(
            {
                "llm.base_url": self.base_edit.text().strip(),
                "llm.model": self.model_edit.text().strip(),
                "asr.provider": str(self.asr_src.currentData() or "auto"),
                "asr.cloud.model": self.asr_cloud_model.currentText().strip(),
                "asr.cloud.base_url": self.asr_cloud_base.text().strip(),
                "@llm.api_key": self.key_edit.text().strip(),
                "@asr.cloud.api_key": self.asr_key.text().strip(),
                "asr.local.model": self.asr_model.currentText(),
                "audio.device": str(self.device_combo.currentData() or "auto"),
                "vision.model": self.vision_model.text().strip() or "deepseek-flash",
                "vision.capture_mode": str(self.vision_mode.currentData() or "all"),
                "vision.effort": str(self.vision_effort.currentData() or ""),
                "lan.port": int(self.lan_port.value()),
                "lan.enabled": bool(self.lan_on.isChecked()),
                "clipboard.enabled": bool(self.clip_on.isChecked()),
            }
        )

    def asr_pending(self) -> dict:
        return {
            "provider": str(self.asr_src.currentData() or "auto"),
            "base_url": self.asr_cloud_base.text().strip(),
            "model": self.asr_cloud_model.currentText().strip(),
            "key": self.asr_key.text().strip(),
        }

    def load_settings_view(self, cfg: dict, devices: list[str], key_ok: bool) -> None:
        self.base_edit.setText(C.get_str(cfg, "llm.base_url", ""))
        self.model_edit.setText(C.get_str(cfg, "llm.model", ""))
        idx = self.asr_model.findText(C.get_str(cfg, "asr.local.model", "small"))
        if idx >= 0:
            self.asr_model.setCurrentIndex(idx)
        isrc = self.asr_src.findData(C.get_str(cfg, "asr.provider", "auto"))
        self.asr_src.setCurrentIndex(max(0, isrc))
        self.asr_cloud_model.setCurrentText(C.get_str(cfg, "asr.cloud.model", "") or "")
        self.asr_cloud_base.setText(C.get_str(cfg, "asr.cloud.base_url", "") or "")
        self.key_edit.clear()
        self.asr_key.clear()
        try:
            from ..asr import describe as _asr_desc
            from ..asr import key_env_of as _asr_key_env

            label, ok, hint = _asr_desc(cfg)
            self.asr_state.setText("识别：" + label)
            self.asr_state.setStyleSheet(f"color:{OK if ok else BAD}; font-size:12px;")
            kenv = _asr_key_env(cfg)
            got = C.env(kenv) if kenv else ""
            origin = C.env_origin(kenv) if kenv else ""
            if got:
                where = f"（来自{origin}）" if origin else ""
                self.asr_key.setPlaceholderText(
                    f"{kenv} 已自动识别 {C.mask_key(got)}{where} · 不用填，要换就填新的"
                )
            else:
                self.asr_key.setPlaceholderText(
                    f"还没填 {kenv} —— 填在这里，保存就能用云端"
                )
            lkey_env = C.get_str(cfg, "llm.api_key_env", "DEEPSEEK_API_KEY")
            self.key_edit.setPlaceholderText(
                f"{lkey_env} 已自动识别 · 留空表示不改"
                if C.env(lkey_env)
                else "API Key（sk-…）· 留空表示不改"
            )
        except Exception as e:  # noqa: BLE001
            self.asr_state.setText(f"识别状态读取失败：{e}")
        lk = C.env(C.get_str(cfg, "llm.api_key_env", "DEEPSEEK_API_KEY"))
        ok_llm = bool(lk) or key_ok
        if lk:
            lorigin = C.env_origin(C.get_str(cfg, "llm.api_key_env", "DEEPSEEK_API_KEY"))
            self.key_state.setText(
                f"Key：已自动识别 {C.mask_key(lk)}"
                + (f"（来自{lorigin}）" if lorigin else "")
                + " · 要换就填新的，留空不动它"
            )
        else:
            self.key_state.setText("Key：还没填 —— 填在下面这个框，保存就生效")
        self.key_state.setStyleSheet(f"color:{OK if ok_llm else BAD}; font-size:12px;")

        self.vision_model.setText(C.get_str(cfg, "vision.model", "deepseek-flash"))
        vmode = (C.get_str(cfg, "vision.capture_mode", "all") or "all").strip().lower()
        ivm = self.vision_mode.findData(vmode)
        self.vision_mode.setCurrentIndex(max(0, ivm))
        eff = C.get_str(cfg, "vision.effort", "minimal")
        ie = self.vision_effort.findData(eff)
        self.vision_effort.setCurrentIndex(max(0, ie))
        self.lan_port.setValue(max(1024, C.get_int(cfg, "lan.port", 8060)))
        self.lan_on.setChecked(C.get_bool(cfg, "lan.enabled", True))
        self.clip_on.setChecked(C.get_bool(cfg, "clipboard.enabled", True))

        cur = C.get_str(cfg, "audio.device", "auto")
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self.device_combo.addItem("自动选择设备", "")
        for d in devices:
            self.device_combo.addItem(d, d)
        i = self.device_combo.findData("" if cur in ("", "auto") else cur)
        self.device_combo.setCurrentIndex(max(0, i))
        self.device_combo.blockSignals(False)

    def set_exclusion(self, state: str) -> None:
        self.excl_state.setText(f"当前状态：{state}")
        color = OK if state == "EXCLUDEFROMCAPTURE" else (WARN if state == "MONITOR" else BAD)
        self.excl_state.setStyleSheet(f"color:{color}; font-weight:600;")

    def set_scale(self, pct: int) -> None:
        self.scale = max(80, min(160, int(pct)))
        self.setStyleSheet(_scaled_qss(self.scale))
        self.resize(*self._fit(int(1120 * self.scale / 100), int(780 * self.scale / 100)))
        self.flash_status(f"界面缩放 {self.scale}%")

    # ---------------------------------------------------------- 页 5：日志
    def _page_log(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(36, 28, 36, 24)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.addWidget(_label("运行日志", "H1"))
        head.addStretch(1)
        self.log_autoscroll = True
        self.log_q_only = False
        self.only_q = QCheckBox("只看问题")
        self.only_q.setToolTip("只留下每道题和题目原文，把识别/耗时的行滤掉")
        self.only_q.toggled.connect(self._toggle_log_filter)
        head.addWidget(self.only_q)
        self.btn_autoscroll = _btn("自动滚动·开")
        self.btn_autoscroll.clicked.connect(self._toggle_log_scroll)
        head.addWidget(self.btn_autoscroll)
        clear = _btn("清空")
        clear.clicked.connect(self._clear_log)
        head.addWidget(clear)
        copy = _btn("复制全部")
        copy.clicked.connect(self._copy_log)
        head.addWidget(copy)
        opener = _btn("打开日志文件")
        opener.clicked.connect(lambda: self.sig_open_folder.emit(str(Path(LOGFILE).parent)))
        head.addWidget(opener)
        lay.addLayout(head)

        lay.addWidget(
            _label(
                "从快捷方式启动时没有控制台，所有输出都在这里；同样的内容也会写进 logs/app.log。"
                "滚轮往上翻会自动暂停跟随，滚回底部自动恢复。",
                "Muted",
            )
        )

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        f = QFont("Cascadia Mono", 9)
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.log_view.setFont(f)
        self.log_view.setStyleSheet(
            "QPlainTextEdit{background:rgba(0,0,0,0.30);border:1px solid rgba(255,255,255,0.06);"
            "border-radius:12px;padding:12px;color:#C8D2E0;}"
        )
        self.log_view.setMaximumBlockCount(4000)
        self.log_follow = True
        self.log_view.verticalScrollBar().valueChanged.connect(self._on_log_scroll)
        lay.addWidget(self.log_view, 1)
        return page

    def _toggle_log_filter(self, on: bool) -> None:
        self.log_q_only = bool(on)
        self._render_log()

    def _keep_log_line(self, line: str) -> bool:
        if not self.log_q_only:
            return True
        if line.startswith("———————— Q"):
            self._q_next = True
            return True
        if getattr(self, "_q_next", False):
            self._q_next = False
            return True
        return False

    def _render_log(self) -> None:
        if not hasattr(self, "log_view"):
            return
        lines = getattr(self, "_log_lines", [])
        self._q_next = False
        shown = [ln for ln in lines if self._keep_log_line(ln)]
        self.log_view.setPlainText("\n".join(shown))
        if self.log_autoscroll and getattr(self, "log_follow", True):
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _on_log_scroll(self, value: int) -> None:
        bar = self.log_view.verticalScrollBar()
        at_bottom = value >= bar.maximum() - 4
        if at_bottom == self.log_follow:
            return
        self.log_follow = at_bottom
        if self.log_autoscroll:
            self.btn_autoscroll.setText("自动滚动·开" if at_bottom else "自动滚动·暂停")

    def _toggle_log_scroll(self) -> None:
        self.log_autoscroll = not self.log_autoscroll
        if self.log_autoscroll:
            self.log_follow = True
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())
        self.btn_autoscroll.setText("自动滚动·开" if self.log_autoscroll else "自动滚动·关")

    def _clear_log(self) -> None:
        self._log_lines = []
        self._q_next = False
        self.log_view.clear()

    def _copy_log(self) -> None:
        try:
            QApplication.clipboard().setText(self.log_view.toPlainText())
            self.flash_status("日志已复制")
        except Exception:  # noqa: BLE001
            pass

    def append_log(self, line: str) -> None:
        if not hasattr(self, "log_view"):
            return
        buf = getattr(self, "_log_lines", None)
        if buf is None:
            buf = self._log_lines = []
        buf.append(line)
        if len(buf) > 4000:
            del buf[: len(buf) - 4000]
        if not self._keep_log_line(line):
            return
        self.log_view.appendPlainText(line)
        if self.log_autoscroll and getattr(self, "log_follow", True):
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())

    # ---------------------------------------------------------- 杂项
    def flash_status(self, text: str) -> None:
        try:
            self.titlebar.state.setText(text[:28])
        except RuntimeError:
            pass

    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0.0, QColor("#0E1019"))
        g.setColorAt(0.35, QColor(BG))
        g.setColorAt(0.70, QColor("#0D0F17"))
        g.setColorAt(1.0, QColor("#0C1020"))
        p.fillRect(self.rect(), g)

    def changeEvent(self, ev) -> None:  # noqa: N802
        if ev.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            self.setWindowState(Qt.WindowState.WindowNoState)
            QTimer.singleShot(0, self.sig_minimize.emit)
        super().changeEvent(ev)

    def closeEvent(self, ev) -> None:  # noqa: N802
        self.sig_close.emit()
        ev.ignore()
