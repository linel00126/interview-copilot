"""采集排除诊断：把 WDA 失败的真实环境原因摊开看清楚。

用法: python -m tools.diag_capture
会打印系统版本、会话类型、DWM 合成状态、窗口样式，
然后真建一个和浮层同样参数的窗口，把两种模式都试一遍并回读。
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from src import config as C  # noqa: E402
from src.overlay import (  # noqa: E402
    WDA_EXCLUDEFROMCAPTURE,
    WDA_MONITOR,
    Overlay,
    ERROR_HINTS,
    get_display_affinity,
    set_display_affinity,
)

SM_REMOTESESSION = 0x1000
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080


def _build() -> tuple[str, int]:
    try:
        v = sys.getwindowsversion()
        return f"{v.major}.{v.minor}.{v.build}", v.build
    except Exception:
        return "unknown", 0


def _dwm_composition() -> str:
    try:
        dwm = ctypes.WinDLL("dwmapi")
        enabled = wintypes.BOOL()
        hr = dwm.DwmIsCompositionEnabled(ctypes.byref(enabled))
        if hr != 0:
            return f"查询失败 hr=0x{hr & 0xFFFFFFFF:x}"
        return "开启" if enabled.value else "关闭（采集排除一定失败）"
    except Exception as e:  # noqa: BLE001
        return f"不可用（{type(e).__name__}）"


def _session() -> str:
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetSystemMetrics.restype = ctypes.c_int
        remote = bool(u.GetSystemMetrics(SM_REMOTESESSION))
        pid = ctypes.windll.kernel32.GetCurrentProcessId()
        sid = wintypes.DWORD()
        ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(sid))
        console = ctypes.windll.kernel32.WTSGetActiveConsoleSessionId()
        same = sid.value == console
        return (
            f"session={sid.value} 控制台={console} "
            f"{'同一会话' if same else '不在交互桌面（会失败）'} · "
            f"远程桌面={remote}"
        )
    except Exception as e:  # noqa: BLE001
        return f"查询失败: {e}"


def main() -> int:
    ver, build = _build()
    print("=" * 62)
    print("  采集排除诊断 (SetWindowDisplayAffinity)")
    print("=" * 62)
    print(f"Windows      : {ver}")
    print(f"DWM 合成     : {_dwm_composition()}")
    print(f"会话         : {_session()}")
    print(f"版本门槛     : {'满足' if build >= 19041 else '低于 19041(Win10 2004)，只能用 MONITOR'}")

    app = QApplication(sys.argv[:1])
    cfg = C.load_config()
    ov = Overlay(cfg)
    ov.show()

    def probe() -> None:
        hwnd = int(ov.winId())
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetWindowLongW.restype = ctypes.c_long
        ex = u.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        flags = [
            name
            for name, bit in (
                ("LAYERED", WS_EX_LAYERED),
                ("TRANSPARENT", WS_EX_TRANSPARENT),
                ("TOOLWINDOW", WS_EX_TOOLWINDOW),
            )
            if ex & bit
        ]
        print(f"\n窗口         : hwnd=0x{hwnd:x} exstyle={','.join(flags) or '无'}")
        print(f"当前 affinity : {ov.affinity_state()}（0x11=EXCLUDEFROMCAPTURE, 0x1=MONITOR）")

        print("\n--- 逐个模式实测 ---")
        for mode, name in ((WDA_EXCLUDEFROMCAPTURE, "EXCLUDEFROMCAPTURE"), (WDA_MONITOR, "MONITOR")):
            ctypes.set_last_error(0)
            ok = set_display_affinity(hwnd, mode)
            err = ctypes.get_last_error()
            back = get_display_affinity(hwnd)
            if ok:
                print(f"  {name:18} OK    回读=0x{back:x}")
            else:
                print(f"  {name:18} FAIL  err={err} {ERROR_HINTS.get(err, '')[:60]}")
                print(f"{'':21}回读=0x{back:x}" if back is not None else "")

        # 复原成代码里真正会用的那个
        for mode in (WDA_EXCLUDEFROMCAPTURE, WDA_MONITOR):
            if set_display_affinity(hwnd, mode):
                break
        print(f"\n结论         : {ov.affinity_state()}")
        app.quit()

    QTimer.singleShot(1200, probe)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())