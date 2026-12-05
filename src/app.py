"""桌面应用入口：主界面 + 浮层 + 托盘。

    python -m src.app          # 图形界面（start.bat 默认走这里）
    python -m src.main         # 只有浮层的老用法（CLI 参数都在那边）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
)

from . import config as C
from . import trayicons
from .clipwatch import ClipWatch
from .engine import Session
from .hotkeys import HotkeyBridge, fmt_hotkey, hotkey_summary, register_hotkeys
from .lan import AnswerServer
from .overlay import Overlay, set_display_affinity
from .profile import PROFILE_DIR
from .safeslot import guard
from .toast import show as show_toast
from .ui.window import MainWindow


class _Probe(QObject):
    """「测一下」按钮的跨线程结果通道。"""

    done = pyqtSignal(bool, str)


def _llm_key_env(cfg: dict) -> str:
    """兼容 llm.api_key_env 与历史文档里的 llm.key_env。"""
    return (
        C.get_str(cfg, "llm.api_key_env", "").strip()
        or C.get_str(cfg, "llm.key_env", "").strip()
        or "DEEPSEEK_API_KEY"
    )


def _icon() -> QIcon:
    """优先用 assets/app.ico（任务栏/托盘/快捷方式同一个图标）。"""
    ico = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
    if ico.exists():
        try:
            return QIcon(str(ico))
        except Exception:  # noqa: BLE001
            pass
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#2F6FEB"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 14, 14)
    p.setPen(QColor("white"))
    f = QFont("Microsoft YaHei UI", 26)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "IC")
    p.end()
    return QIcon(pm)


def _set_app_id() -> None:
    """让任务栏把窗口归到这个 AppUserModelID 下，图标才不会被 python 顶掉。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("wzt.interview-copilot")
    except Exception:  # noqa: BLE001
        pass


def hide_taskbar(widget) -> bool:
    """把窗口从任务栏和 Alt+Tab 里摘掉，窗口本身照常显示（WS_EX_TOOLWINDOW）。

    任务栏上挂着一个「面试助手」按钮太扎眼；托盘图标还在，随时能点回来。
    """
    try:
        import ctypes

        u = ctypes.windll.user32
        hwnd = int(widget.winId())
        GWL_EXSTYLE, WS_EX_TOOLWINDOW = -20, 0x00000080
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_FRAMECHANGED = 0x0001, 0x0002, 0x0004, 0x0020
        ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if ex & WS_EX_TOOLWINDOW:
            return True
        u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOOLWINDOW)
        u.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                       SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_FRAMECHANGED)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[ui] 隐藏任务栏按钮失败：{e}", flush=True)
        return False


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="interview-copilot-app")
    ap.add_argument("--context", default="", help="附加的岗位/项目背景")
    ap.add_argument("--no-hotkeys", action="store_true")
    ap.add_argument("--start-now", action="store_true", help="启动后立刻开始采集")
    ap.add_argument(
        "--feed",
        default="",
        help="离线喂音：wav 文件或目录。不播声音、不占设备，只走「识别→作答→浮层」",
    )
    ap.add_argument("--feed-gap", type=float, default=2.5, help="每段之间的间隔秒数")
    ap.add_argument("--import-note", default="", help="启动后导入一份面经（用于自测这条路径）")
    ap.add_argument("--import-resume", default="", help="启动后导入一份简历文件（PDF/DOCX），写完自动退出")
    ap.add_argument("--exit-after", type=float, default=0.0, help="跑指定秒数后自动退出（自测用）")
    return ap.parse_args(argv)


# 离线喂音的全局状态（--feed 用）
_feed_files: list[str] = []
_feed_gap: float = 2.5


def _collect_feed(spec: str) -> list[str]:
    if not spec:
        return []
    p = Path(spec)
    if p.is_dir():
        return [str(x) for x in sorted(p.glob("*.wav"))]
    return [str(p)] if p.exists() else []


def _setup_logging():
    """接管 print：写 logs/app.log，界面准备好后再接一路到「运行日志」页。"""
    from . import logsetup

    try:
        return logsetup.install()
    except Exception:  # noqa: BLE001
        return None


def add_note_file(notes_dir: Path, src: Path) -> tuple[Path, bool]:
    """把面经文件放到 profile/notes，返回 (目标路径, 是否真的复制了)。

    源文件本来就在 notes 目录里时要当成已到位——以前直接 copy2 会抛
    shutil.SameFileError（OSError 子类），用户看到的是「导入失败」。
    """
    import shutil

    notes_dir.mkdir(parents=True, exist_ok=True)
    dst = notes_dir / src.name
    try:
        if dst.exists() and dst.samefile(src):
            return dst, False
    except OSError:
        pass
    shutil.copy2(src, dst)
    return dst, True


def _pid_image(pid: int) -> str:
    """取进程映像名；进程不存在返回 ""。Windows 用 ctypes，别的平台退回 /proc。"""
    if os.name != "nt":
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
                return f.read().strip()
        except OSError:
            return ""
    import ctypes
    from ctypes import wintypes as wt

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE
    h = k32.OpenProcess(0x1000 | 0x00100000, False, wt.DWORD(pid))
    if not h:
        return ""
    try:
        code = wt.DWORD(0)
        if k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:
            return ""                      # 259 = STILL_ACTIVE；别的值说明已经结束（僵尸口）
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return "?"
        return Path(buf.value).name
    finally:
        k32.CloseHandle(h)


def _reclaim_stale_lock(lock, lock_path: Path) -> None:
    """上一次被强杀 / 崩溃走后留下的 .app.lock：pid 已经不在（或被别的进程占用）就删掉，
    否则程序从此再也启动不了，用户只会看到「已经在运行」然后窗口自己消失。"""
    ok, pid, _host, appname = lock.getLockInfo()
    if not ok:
        return
    image = _pid_image(int(pid))
    ours = image.lower().startswith("python")
    if image and ours and int(pid) != os.getpid():
        return
    try:
        lock.removeStaleLockFile()
        print(
            f"[app] 清理残留锁 .app.lock（记录 pid={pid} app={appname}，实际进程 {image or '已退出'}）",
            flush=True,
        )
    except Exception as e:  # noqa: BLE001
        print(f"[app] 残留锁清理失败：{e}", flush=True)


def lan_dialog(parent, url: str, token: str, on_copy=None):
    """手机答案页的弹窗（不 exec，调用方决定怎么显示）。"""

    from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

    from .qrhelp import qr_pixmap

    dlg = QDialog(parent)
    dlg.setWindowTitle("手机看答案")
    dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    dlg.setStyleSheet("QDialog{background:#0D0F14;} QLabel{color:#E8ECF4;}")
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 16, 18, 14)
    lay.setSpacing(10)

    pm = qr_pixmap(url, box=6)
    if pm is not None:
        pic = QLabel()
        pic.setPixmap(pm)
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(pic)
    else:
        lay.addWidget(QLabel("（没装 qrcode 库，直接手输下面地址）"))

    code = QLabel(
        f"连接码 <b style='color:#A29BFE'>{token}</b>　同一 WiFi 下用手机浏览器打开"
    )
    code.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(code)

    addr = QLabel(url)
    addr.setWordWrap(True)
    addr.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    addr.setStyleSheet("color:#6B7394;font-size:12px;")
    addr.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.addWidget(addr)

    tip = QLabel(
        "手机上这份答案和电脑上的一样，电脑那边可以把浮层完全隐藏——\n"
        "摄像头拍屏幕也就拍不到任何东西。手机自己打字提问也能收到答案。"
    )
    tip.setWordWrap(True)
    tip.setStyleSheet("color:#6B7394;font-size:12px;")
    lay.addWidget(tip)

    btns = QDialogButtonBox()
    btns.addButton("复制地址", QDialogButtonBox.ButtonRole.ActionRole).clicked.connect(
        lambda: (
            QApplication.clipboard().setText(url),
            on_copy and on_copy("地址已复制"),
        )
    )
    btns.addButton("关掉", QDialogButtonBox.ButtonRole.RejectRole).clicked.connect(dlg.reject)
    lay.addWidget(btns)

    dlg.resize(340, 470)
    return dlg


def main(argv: list[str] | None = None) -> int:
    global _feed_files, _feed_gap
    args = _parse_args(argv)
    _feed_files = _collect_feed(args.feed)
    _feed_gap = max(0.5, float(args.feed_gap))
    if _feed_files:
        args.start_now = True
    _setup_logging()
    from .safeslot import install as _install_guard

    _install_guard()
    _set_app_id()
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(_icon())

    # ---- 单实例：两份进程会各注册一遍热键、各自采同一路音频，互相打架
    from PyQt6.QtCore import QLockFile

    lock_path = C.ROOT / ".app.lock"
    lock = QLockFile(str(lock_path))
    lock.setStaleLockTime(0)          # 僵尸锁交给 pid 检测，不按时间猜
    _reclaim_stale_lock(lock, lock_path)
    if not lock.tryLock(150):
        from PyQt6.QtWidgets import QMessageBox as _Box

        box = _Box(
            _Box.Icon.Information,
            "已经在运行",
            "interview-copilot 已经开着一个了。\n\n"
            "去托盘图标点一下就能回到主界面；要重开请先关掉那个窗口。",
            _Box.StandardButton.Ok,
        )
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        QTimer.singleShot(8000, box.accept)  # 没人点也别把进程挂在这儿
        box.exec()
        return 0

    try:
        cfg = C.load_config()
    except Exception as e:  # noqa: BLE001
        QMessageBox.critical(None, "配置错误", str(e))
        lock.unlock()
        return 2

    # 网络加速要在任何请求之前
    try:
        from .fastdns import install_from_config

        install_from_config(cfg, status=lambda m: print(f"[dns] {m}", flush=True))
    except Exception as e:  # noqa: BLE001
        print(f"[dns] 跳过：{e}", flush=True)

    overlay = Overlay(cfg)
    overlay.hide()
    overlay.setWindowIcon(_icon())
    win = MainWindow(cfg)

    # 任务栏里不留按钮：主窗口和浮层都摘掉（托盘还在，双击就回来）
    for _w, _name in ((win, "主窗口"), (overlay, "浮层")):
        if hide_taskbar(_w):
            print(f"[ui] {_name}已从任务栏隐藏（Alt+Tab 也看不到）", flush=True)

    # 把 print 的同一路输出接进「运行日志」页
    try:
        from . import logsetup
        from .ui.logbus import BUS

        BUS.sig_line.connect(win.append_log)
        logsetup.attach_ui(BUS.sig_line.emit)
    except Exception as e:  # noqa: BLE001
        print(f"[log] 界面日志未接上: {e}", flush=True)

    session = Session(cfg, overlay, context=args.context, status=lambda m: _status(win, overlay, m))

    st = session.stats()
    try:
        from .asr import describe as _asr_desc

        asr_label, _asr_ok, _asr_hint = _asr_desc(cfg)
    except Exception as e:  # noqa: BLE001
        asr_label = f"识别初始化失败（{e}）"
    print(
        f"[config] LLM={C.get_str(cfg, 'llm.base_url', '')} · 模型={C.get_str(cfg, 'llm.model', '')}"
        f" · ASR={asr_label}"
        f" · 设备={'自动' if C.get_str(cfg, 'audio.device', 'auto') in ('', 'auto') else C.get_str(cfg, 'audio.device', '')}",
        flush=True,
    )
    print(
        f"[profile] 简历 {st['resume']} 字 · JD {st['jd']} 字 · 面经 {st['notes']} 条",
        flush=True,
    )
    # 云端识别一旦连不上要立刻能答，所以本地模型在启动时就开始预热（后台线程）。
    try:
        from .asr import env_hint as _env_hint
        from .asr import key_env_of as _key_env_of
        from .asr import preload_local as _preload_local, resolve_provider as _provider

        _masked, _origin = _env_hint(cfg)
        if _masked:
            print(
                f"[asr] 已自动识别 {_key_env_of(cfg)}（来自{_origin or '环境'}）：{_masked}"
                f" · 界面里不用再填",
                flush=True,
            )
        if _provider(cfg) == "cloud" and C.get_bool(
            cfg, "asr.preload_local_fallback", True
        ):
            _preload_local(cfg)
    except Exception as e:  # noqa: BLE001
        print(f"[asr] 预热入口失败：{e}", flush=True)
    print(
        "[app] 无控制台模式，日志见 logs/app.log（这条界面里也能看）", flush=True
    )

    def _status(w: MainWindow, o: Overlay, msg: str) -> None:
        # 这个回调会被采集线程调用：退出瞬间 Qt 控件可能已经销毁，
        # 任何一句 emit/flash 抛 RuntimeError 都会把进程带走，所以整段兜住。
        try:
            print(f"[status] {msg}", flush=True)
        except Exception:
            pass
        for fn in (lambda: o.sig_status.emit(msg), lambda: w.flash_status(msg)):
            try:
                fn()
            except Exception:
                pass

    # ---------------------------------------------------------- 手机答案页
    # 事件流：浮层收到的每一段文字顺手推给手机；Hub 是线程安全的，
    # 服务没起来时这些调用只是写内存，不会有副作用。
    lan = AnswerServer(cfg)
    overlay.sig_question.connect(lan.set_question)
    overlay.sig_delta.connect(lan.append)
    overlay.sig_clear.connect(lan.clear)

    @guard
    def ensure_lan() -> str:
        """按需起服务（第一次扫码或开始面试时），返回手机地址；关掉就返回空串。"""
        if not C.get_bool(cfg, "lan.enabled", True):
            return ""
        if lan.running:
            return lan.url
        url = lan.start()
        if url:
            refresh_readiness()
        return url

    @guard
    def show_lan_page() -> None:
        url = ensure_lan()
        if not url:
            QMessageBox.warning(win, "手机答案页", "局域网服务没起来，检查 lan.enabled / 端口是否被占。")
            return
        dlg = lan_dialog(win, url, lan.token, on_copy=lambda m: win.flash_status(m))
        dlg.show()
        # 这个弹窗本身也要排除在截屏外，否则扫码更显眼
        try:
            set_display_affinity(int(dlg.winId()), 0x11)
        except Exception:  # noqa: BLE001
            pass
        dlg.exec()

    # ---------------------------------------------------------- 视图刷新
    @guard
    def refresh_profile_view(reload_session: bool = False, notes_only: bool = False) -> None:
        p = session.reload_profile() if reload_session else session.profile
        notes = [d.title for d in (p.notes.docs() if p.notes else [])]
        if notes_only:
            win.set_notes(notes)          # 别覆盖编辑框里还没保存的字
            refresh_readiness()
            return
        win.load_profile_view(p.resume, p.jd, p.style, notes)
        refresh_readiness()

    @guard
    def refresh_records() -> None:
        import json

        rows: list[tuple[str, str]] = []
        d = session.recorder.dir
        if d.exists():
            for f in sorted(d.glob("*.json"), reverse=True)[:60]:
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                qa = data.get("qa") or []
                title = f"{data.get('id', f.stem)}（{len(qa)} 问）"
                text = "\n\n".join(
                    f"[{i}] 问：{x.get('q','')}\n答：{x.get('a','')}"
                    for i, x in enumerate(qa, 1)
                )
                rows.append((title, text or "（空）"))
        win.load_records(rows)

    @guard
    def refresh_settings(devices: list[str] | None = None) -> None:
        key_ok = bool(C.env(_llm_key_env(cfg)))
        names = devices or _device_names()
        win.load_settings_view(cfg, names, key_ok)
        overlay.set_devices(names, C.get_str(cfg, "audio.device", "auto"))
        win.set_exclusion(overlay.affinity_state())

    def _asr_readiness(cfg: dict) -> tuple[str, bool, str]:
        try:
            from .asr import describe as asr_describe

            return asr_describe(cfg)
        except Exception as e:  # noqa: BLE001
            return (f"识别初始化失败：{e}", False, "")

    def refresh_readiness() -> None:
        """开播检查：设备 / 识别 / 密钥 / 资料 / 手机页 / 读屏，缺哪个点哪行跳过去。"""
        key_ok = bool(C.env(_llm_key_env(cfg)))
        st = session.stats()
        dev = C.get_str(cfg, "audio.device", "auto")
        try:
            from .vision import VisionSolver

            v_ok, v_why = VisionSolver(cfg).available()
        except Exception as e:  # noqa: BLE001
            v_ok, v_why = False, f"读屏初始化失败：{e}"
        lan_ok = lan.running
        lan_text = (
            f"{lan.ip}:{lan.port} · 码 {lan.token}" if lan_ok
            else ("已关闭（lan.enabled=false）" if not C.get_bool(cfg, "lan.enabled", True)
                  else "开始面试时自动开，点这里现在就看")
        )
        win.set_readiness(
            {
                "device": ("自动选择（按音量挑）" if dev in ("", "auto") else dev[:20], True, ""),
                "asr": _asr_readiness(cfg),
                "key": ("已配置" if key_ok else "未配置，答案不会生成", key_ok, "去填"),
                "profile": (
                    f"简历 {st['resume']} 字 · 面经 {st['notes']} 条",
                    bool(st["resume"] or st["notes"]),
                    "去导入",
                ),
                "lan": (lan_text, lan_ok, "开" if not lan_ok else ""),
                "vision": (v_why if not v_ok else f"可用 · {v_why}", v_ok, "" if v_ok else "去配"),
            }
        )

    def _device_names() -> list[str]:
        try:
            import pythoncom  # type: ignore

            pythoncom.CoInitialize()
        except Exception:
            pass
        try:
            import soundcard as sc  # type: ignore

            return [str(s.name) for s in sc.all_speakers()]
        except Exception:
            return []

    # ---------------------------------------------------------- 会话控制
    @guard
    def start_session() -> None:
        if session.running:
            return
        feed = list(_feed_files)
        session.start(capture=not feed)   # 喂文件时不占音频设备，也不出声
        overlay.show()
        overlay.raise_()
        hide_taskbar(overlay)
        win.set_running(True)
        url = ensure_lan()                # 手机那一路同时开，方便随时把浮层关掉
        if url:
            print(f"[lan] 面试期间手机可看：{url}", flush=True)
        st = session.stats()
        _status(win, overlay, f"面试开始 · 简历{st['resume']}字 · 面经{st['notes']}条")
        for err in st.get("errors") or []:
            print(f"[profile] {err}", flush=True)
        if feed:
            n = session.feed_files(feed, gap_s=_feed_gap)
            print(f"[feed] 待喂 {n} 段（间隔 {_feed_gap:.1f}s，全程不出声）", flush=True)
            _status(win, overlay, f"离线喂音 {n} 段 · 识别→作答 · 不播声音")

            # 每 2 秒把「浮层里真实显示了几个字」写进日志，
            # 这样测试能证明答案确实进了黑框，而不是只到了日志。
            # 只在变化时打一行，喂完就自己停，别刷屏。
            def _watch_overlay() -> None:
                txt = overlay.body.toPlainText().strip()
                st2 = session.stats()
                mark = (len(txt), st2["records"])
                if mark == _watch_last[0]:
                    _watch_quiet[0] += 1
                    if _watch_quiet[0] >= 3:
                        timer.stop()
                    return
                _watch_last[0] = mark
                _watch_quiet[0] = 0
                print(
                    f"[feed] 浮层 {mark[0]} 字 · 记录 {mark[1]} 条",
                    flush=True,
                )

            _watch_last = [(-1, -1)]
            _watch_quiet = [0]
            timer = QTimer(win)
            timer.timeout.connect(_watch_overlay)
            timer.start(2000)

    @guard
    def stop_session() -> None:
        if not session.running:
            return
        session.stop()
        path = session.export()
        win.set_running(False)
        refresh_records()
        _status(win, overlay, f"面试结束，已保存 {path.name if path else '记录'}")

    @guard
    def toggle_overlay() -> None:
        if not overlay.isVisible() and not session.running:
            start_session()
            return
        overlay.toggle_visible()

    # ---------------------------------------------------------- 接线
    win.sig_start.connect(start_session)
    win.sig_stop.connect(stop_session)
    win.sig_open_overlay.connect(toggle_overlay)
    win.sig_export.connect(lambda: (session.export(), refresh_records(), win.flash_status("已导出记录")))
    win.sig_device.connect(lambda hint: (session.restart_capture(hint) if session.running else None))
    overlay.sig_send_text.connect(session.ask_text)
    overlay.sig_auto_toggle.connect(
        lambda: session.worker and setattr(session.worker, "auto_answer", overlay.auto_answer)
    )
    overlay.sig_export.connect(lambda: (session.export(), refresh_records(), overlay.flash("已导出本场记录")))
    overlay.sig_open_profile.connect(lambda: _open_dir(str(PROFILE_DIR)))
    overlay.sig_device_selected.connect(
        lambda hint: session.restart_capture(hint) if session.running else None
    )
    overlay.sig_panic.connect(lambda: _shutdown(ask=False))
    overlay.sig_lan_page.connect(show_lan_page)
    overlay.sig_stop_gen.connect(session.stop_generating)

    @guard
    def solve_screen() -> None:
        if not session.running:
            overlay.flash("还没开始面试，先点开始（读屏要截当前屏幕）")
            return
        session.solve_screen()

    overlay.sig_solve_screen.connect(lambda _hint="": solve_screen())

    @guard
    def save_profile() -> None:
        base = Path(C.get_str(cfg, "profile.dir", "") or PROFILE_DIR)
        base.mkdir(parents=True, exist_ok=True)
        (base / "resume.txt").write_text(win.resume_edit.toPlainText(), encoding="utf-8")
        (base / "jd.txt").write_text(win.jd_edit.toPlainText(), encoding="utf-8")
        (base / "style.txt").write_text(win.style_edit.text(), encoding="utf-8")
        refresh_profile_view(reload_session=True)
        refresh_readiness()
        win.flash_status("资料已保存并重载")

    @guard
    def save_settings(patch: dict) -> None:
        # 以 @ 开头的是密钥：不进 settings.json，写进项目根的 .env（明文，只在本机）
        raw_secrets = {k[1:]: (v or "").strip() for k, v in patch.items() if k.startswith("@")}
        patch = {k: v for k, v in patch.items() if not k.startswith("@")}
        wrote: list[str] = []
        env_map: dict[str, str] = {}
        for name, val in raw_secrets.items():
            if not val:
                continue  # 留空 = 不改
            if name == "asr.cloud.api_key":
                from .asr import key_env_of

                env_map[key_env_of(cfg) or "OPENAI_API_KEY"] = val
            elif name == "llm.api_key":
                env_map[_llm_key_env(cfg)] = val
        if env_map:
            try:
                C.write_env(env_map)
                wrote = sorted(env_map)
                print("[key] 已写进 .env：" + "、".join(wrote), flush=True)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(win, "Key 保存失败", str(e))
                return
        try:
            path = C.save_user_settings(patch)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(win, "保存失败", str(e))
            return
        cfg.clear()
        cfg.update(C.load_config())
        # 端口/开关改了要真生效：手机页在跑就按新端口重开，剪贴板按新的 enabled 启停
        try:
            was_on = lan.running
            lan.stop()
            if was_on and C.get_bool(cfg, "lan.enabled", True):
                lan.port = C.get_int(cfg, "lan.port", 8060)
                lan.start()
        except Exception as e:  # noqa: BLE001
            print(f"[lan] 按新端口重开失败: {e}", flush=True)
        try:
            clip.cfg = cfg
            clip.enabled = C.get_bool(cfg, "clipboard.enabled", True)
            if clip.enabled and not clip.running:
                clip.start()
            elif not clip.enabled:
                clip.stop()
        except Exception as e:  # noqa: BLE001
            print(f"[clip] 应用新开关失败: {e}", flush=True)
        try:
            if session.reload_backends(cfg):
                print("[cfg] 改了 Key/模型，已热加载到正在跑的会话", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[cfg] 热加载失败: {e}", flush=True)
        refresh_settings()
        refresh_readiness()
        extra = f" · {'、'.join(wrote)} 已写进 .env" if wrote else ""
        win.flash_status(f"设置已保存到 {path.name}{extra}")
        # 状态行在页面底部，很多人点完保存不看那里；弹个一秒的小窗更明确
        try:
            show_toast("保存成功", 1000)
        except Exception as e:  # noqa: BLE001
            print(f"[ui] 提示窗显示失败: {e}", flush=True)

    @guard
    def test_cloud_asr() -> None:
        """拿 1 秒静音真打一次云端：验 Key / Base URL / 模型对不对，不用等面试。"""
        from .asr import CloudASR, key_env_of

        p = win.asr_pending()
        kenv = key_env_of(cfg) or "OPENAI_API_KEY"
        if not (p["key"] or C.env(kenv)):
            win.flash_status("先把 Key 填进那个框，再点「测一下」")
            return
        tmp = json.loads(json.dumps(cfg, ensure_ascii=False))
        cloud = tmp.setdefault("asr", {}).setdefault("cloud", {}) or {}
        if p["base_url"]:
            cloud["base_url"] = p["base_url"]
        if p["model"]:
            cloud["model"] = p["model"]
        tmp["asr"]["provider"] = "cloud"
        win.asr_test.setEnabled(False)
        win.flash_status("正在用 1 秒静音试云端…")

        def work() -> None:
            import time as _t

            import numpy as _np

            old = os.environ.get(kenv)
            if p["key"]:
                os.environ[kenv] = p["key"]  # 只在这次测试里生效，测完还原
            try:
                sol = CloudASR(tmp)
                ok, why = sol.available()
                if not ok:
                    probe.done.emit(False, f"不可用：{why}")
                    return
                t0 = _t.time()
                sol.transcribe(_np.zeros(16000, dtype=_np.float32))
                ms = int((_t.time() - t0) * 1000)
                probe.done.emit(True, f"云端可用 · {ms}ms · {sol.name}")
            except Exception as e:  # noqa: BLE001
                probe.done.emit(False, f"{type(e).__name__}: {e}"[:200])
            finally:
                if p["key"]:
                    if old is None:
                        os.environ.pop(kenv, None)
                    else:
                        os.environ[kenv] = old

        threading.Thread(target=work, daemon=True, name="probe-asr").start()

    @guard
    def import_note(path: str) -> None:
        base = Path(C.get_str(cfg, "profile.dir", "") or PROFILE_DIR) / "notes"
        try:
            dst, copied = add_note_file(base, Path(path))
        except OSError as e:
            QMessageBox.warning(win, "导入失败", str(e))
            return
        _reload_notes()
        how = "已在资料目录，直接重载" if not copied else "已复制到 profile/notes"
        win.flash_status(f"{dst.name} {how} · 共 {session.profile.notes_count()} 条要点")

    @guard
    def delete_note(name: str) -> None:
        base = Path(C.get_str(cfg, "profile.dir", "") or PROFILE_DIR) / "notes"
        for p in base.glob(f"{name}.*"):
            try:
                p.unlink()
            except OSError:
                pass
        _reload_notes()
        win.flash_status(f"已删除 {name}")

    @guard
    def _reload_notes() -> None:
        """只重载资料索引 + 面经列表，不碰编辑框（否则未保存的简历会被清空）。"""
        session.reload_profile()
        refresh_profile_view(reload_session=False, notes_only=True)
        print(f"[profile] 面经重载 · {session.profile.notes_count()} 条要点", flush=True)

    @guard
    def diagnose() -> None:
        from .overlay import ERROR_HINTS, facts_line

        state = overlay.affinity_state()
        hint = ERROR_HINTS.get(overlay.last_error, "")
        QMessageBox.information(
            win,
            "采集排除诊断",
            f"状态：{state}\n{hint}\n\n报障一行：\n{facts_line(overlay.last_error)}\n\n"
            "要更细的报告请双击 diagnose.bat。",
        )

    win.sig_save_profile.connect(save_profile)
    win.sig_save_settings.connect(save_settings)
    probe = _Probe()

    def _probe_done(ok: bool, msg: str) -> None:
        win.asr_test.setEnabled(True)
        print(f"[probe] {msg}", flush=True)
        win.flash_status(("✅ " if ok else "⚠ ") + msg)
        refresh_readiness()

    probe.done.connect(_probe_done)
    win.sig_test_asr.connect(test_cloud_asr)
    win.sig_import_note.connect(import_note)
    win.sig_delete_note.connect(delete_note)
    win.sig_diagnose.connect(diagnose)
    win.sig_open_folder.connect(_open_dir)
    win.sig_jump.connect(win.goto)

    @guard
    def apply_scale(pct: int) -> None:
        win.set_scale(pct)
        try:
            C.save_user_settings({"ui.scale": int(pct)})
        except Exception as e:  # noqa: BLE001
            print(f"[ui] 保存缩放失败: {e}", flush=True)

    win.sig_scale.connect(apply_scale)

    @guard
    def run_selftest(key: str) -> None:
        from PyQt6.QtCore import QProcess

        mod = {
            "audio": "tools.selftest_audio",
            "asr": "tools.selftest_asr",
            "overlay": "tools.selftest_overlay",
        }.get(key)
        if not mod:
            return
        win.flash_status(f"自检中：{key} …")
        proc = QProcess(win)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.setWorkingDirectory(str(Path(__file__).resolve().parent.parent))

        def done(code: int, _status) -> None:
            out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
            tail = "\n".join(out.strip().splitlines()[-14:]) or "(无输出)"
            win.flash_status(f"自检结束：{key}")
            QMessageBox.information(win, f"自检 · {key}", f"退出码 {code}\n\n{tail}")
            proc.deleteLater()

        proc.finished.connect(done)
        proc.start(sys.executable, ["-m", mod])

    win.sig_selftest.connect(run_selftest)

    # ---------------------------------------------------------- 剪贴板监听
    clip = ClipWatch(
        cfg,
        is_running=lambda: session.running,
        answer_source=lambda: (session.worker.last_answer if session.worker else ""),
    )

    @guard
    def _on_clip(text: str) -> None:
        if not session.running:
            return
        head = text.replace("\n", " ")
        if len(head) > 30:
            head = head[:30] + "…"
        overlay.flash(f"📋 剪贴板：{head}")
        _status(win, overlay, f"剪贴板捕获 {len(text)} 字 · 作答中…")
        session.ask_text(text)

    clip.sig_text.connect(_on_clip)
    clip.start()

    @guard
    def copy_answer() -> None:
        overlay.copy_current()
        # 一键复制出去的答案别再被剪贴板监听当成新问题答一遍
        try:
            from PyQt6.QtWidgets import QApplication

            clip.ignore(QApplication.clipboard().text())
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------- 托盘
    tray = QSystemTrayIcon(_icon(), app)
    cur_icon = C.get_str(cfg, "tray.icon", "bluetooth") or "bluetooth"
    tray.setIcon(trayicons.make(cur_icon))
    menu = QMenu()
    menu.addAction("显示主界面", lambda: (win.showNormal(), win.raise_(), win.activateWindow()))
    menu.addAction("显示 / 隐藏浮层", toggle_overlay)
    menu.addAction("隐藏浮层（不留痕）", lambda: overlay.hide())
    menu.addSeparator()
    menu.addAction("手机看答案（扫码）", show_lan_page)
    menu.addAction("读屏解题", solve_screen)
    menu.addSeparator()
    menu.addAction("开始面试", start_session)
    menu.addAction("结束面试", stop_session)

    @guard
    def set_tray_icon(kind: str) -> None:
        nonlocal cur_icon
        cur_icon = kind or "app"
        tray.setIcon(trayicons.make(cur_icon))
        for k, act in ico_acts.items():
            act.setChecked(k == cur_icon)
        try:
            C.save_user_settings({"tray.icon": cur_icon})
        except Exception as e:  # noqa: BLE001
            print(f"[tray] 保存图标偏好失败: {e}", flush=True)
        print(f"[tray] 图标切到 {cur_icon}（{trayicons.LABELS.get(cur_icon, '')}）", flush=True)

    menu.addSeparator()
    ico_menu = menu.addMenu("托盘图标")
    ico_acts: dict = {}
    for kind, label in trayicons.LABELS.items():
        act = ico_menu.addAction(label)
        act.setCheckable(True)
        act.setChecked(kind == cur_icon)
        act.triggered.connect(lambda _c=False, k=kind: set_tray_icon(k))
        ico_acts[kind] = act

    menu.addSeparator()
    menu.addAction("退出", lambda: _shutdown(ask=True))
    tray.setContextMenu(menu)
    # 提示文字也用中性标题：任务栏弹出来的气球别写「面试助手」
    tray.setToolTip(C.get_str(cfg, "overlay.title", "System Monitor"))
    tray.activated.connect(
        lambda reason: (win.showNormal(), win.raise_())
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick
        else None
    )
    tray.show()

    # ---------------------------------------------------------- 退出
    @guard
    def _shutdown(ask: bool = True) -> None:
        if ask and session.running:
            ok = QMessageBox.question(win, "退出", "面试还在进行，确定退出？")
            if ok != QMessageBox.StandardButton.Yes:
                return
        session.stop()
        try:
            session.export()
        except Exception:
            pass
        for stop_fn in (lambda: clip.stop(), lan.stop()):
            try:
                stop_fn()
            except Exception:
                pass
        try:
            import keyboard  # type: ignore

            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        tray.hide()
        # 注意：窗口可见时 Qt 的 quit() 偶尔不生效（事件循环不退出），exit(0) 一定生效
        app.exit(0)

    def _toggle_hotkey_hint() -> str:
        raw = C.get_str(cfg, "hotkeys.toggle_visible", "").strip()
        return fmt_hotkey(raw) if raw else "Ctrl+Alt+H"

    def refresh_hotkey_labels() -> None:
        win.hotkey_label.setText(hotkey_summary(cfg))
        win.side_hotkey.setText(f"{_toggle_hotkey_hint()} 显隐浮层")

    def hide_to_tray() -> None:
        """最小化＝收进托盘：任务栏没有按钮，最小化会冻出一块黑框残留，所以直接藏。"""
        win.hide()
        hint_hk = _toggle_hotkey_hint()
        print(f"[ui] 已收进托盘（{hint_hk} 或双击托盘图标叫回来）", flush=True)
        try:
            tray.showMessage(
                "已收进托盘",
                f"按 {hint_hk} 或双击这个图标叫回来",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
        except Exception as e:  # noqa: BLE001
            print(f"[ui] 托盘气泡失败：{e}", flush=True)

    win.sig_minimize.connect(hide_to_tray)
    win.sig_close.connect(lambda: _shutdown(ask=True))
    app.aboutToQuit.connect(lambda: session.stop())

    # ---------------------------------------------------------- 热键
    hk_bridge = HotkeyBridge(win)
    if not args.no_hotkeys:
        hk_handlers = {
            "toggle_visible": overlay.toggle_visible,
            "clear": overlay.clear_all,
            "clear_context": session.reset_context,
            "click_through": overlay.toggle_click_through,
            "ask": session.answer_latest,
            "copy": copy_answer,
            "solve_screen": solve_screen,
            "lan_page": show_lan_page,
            "panic": lambda: _shutdown(ask=False),
        }
        for i in range(1, 5):
            hk_handlers[f"answer_{i}"] = lambda n=i: session.reanswer(n)
        register_hotkeys(cfg, hk_bridge, hk_handlers)

    # ---------------------------------------------------------- 初始填充
    QTimer.singleShot(150, lambda: refresh_profile_view(False))
    QTimer.singleShot(250, refresh_records)
    QTimer.singleShot(400, lambda: refresh_settings())
    QTimer.singleShot(500, refresh_readiness)
    QTimer.singleShot(1000, refresh_hotkey_labels)
    QTimer.singleShot(1400, lambda: win.set_exclusion(overlay.affinity_state()))

    # 会话仪表盘：每秒把"答了几题 / 首字延迟"喂给界面
    dash = QTimer()
    dash.setInterval(1000)
    dash.timeout.connect(lambda: _feed_dashboard())
    dash.start()

    @guard
    def _feed_dashboard() -> None:
        w = session.worker
        if not w:
            return
        hist = w.ttft_history
        avg = sum(hist) / len(hist) if hist else 0.0
        last = hist[-1] if hist else 0.0
        win.session_stats(w.answer_count, last, avg)

    win.show()
    if args.start_now:
        QTimer.singleShot(600, start_session)

    if args.import_note:
        @guard
        def _import_and_report() -> None:
            import_note(args.import_note)
            st = session.stats()
            p = session.profile
            print(
                f"[note] 导入完成 · 面经 {st['notes']} 条 · 列表 {win.notes_list.count()} 项"
                f" · 解析错误 {len((p.notes.errors if p.notes else []))} 条",
                flush=True,
            )
            if p.notes and p.notes.errors:
                for err in p.notes.errors:
                    print(f"[note] {err}", flush=True)

        QTimer.singleShot(700, _import_and_report)

    if args.import_resume:

        def _import_resume() -> None:
            from .profile import extract_text
            from pathlib import Path as _P

            src = _P(args.import_resume)
            try:
                text = (extract_text(src) or "").strip()
            except Exception as exc:  # noqa: BLE001
                print(f"[resume] 解析失败：{exc}", flush=True)
                return
            if len(text) < 20:
                print(f"[resume] 只提取到 {len(text)} 个字，这份文件没有文字层（扫描件？）", flush=True)
                return
            (C.ROOT / "profile" / "resume.txt").write_text(text, encoding="utf-8")
            session.reload_profile()
            st = session.stats()
            print(f"[resume] 已写入 · {len(text)} 字 · 生效后简历 {st['resume']} 字", flush=True)

        QTimer.singleShot(1200, _import_resume)

    if args.exit_after > 0:
        QTimer.singleShot(int(args.exit_after * 1000), lambda: _shutdown(ask=False))

    try:
        return int(app.exec() or 0)
    except KeyboardInterrupt:
        return 0
    finally:
        try:
            lock.unlock()
        except Exception:  # noqa: BLE001
            pass


def _open_dir(path: str) -> None:
    try:
        os.makedirs(path, exist_ok=True)
        os.startfile(path)  # noqa: S606
    except Exception as e:  # noqa: BLE001
        print(f"[app] 打开目录失败 {path}: {e}", flush=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(1)
