"""创建桌面 / 开始菜单快捷方式（Windows .lnk）。

快捷方式指向 pythonw.exe -m src.app：双击不弹黑框，直接进主界面。
图标用 assets/app.ico。

用法:
  python -m tools.make_shortcut              # 桌面 + 开始菜单
  python -m tools.make_shortcut --desktop    # 只要桌面
  python -m tools.make_shortcut --remove     # 删掉快捷方式
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "interview-copilot.lnk"


def _pythonw() -> str:
    """优先同目录的 pythonw.exe，其次 python.exe。"""
    exe = Path(sys.executable)
    cand = exe.with_name("pythonw.exe")
    return str(cand if cand.exists() else exe)


def _shell():
    import win32com.client  # type: ignore

    return win32com.client.Dispatch("WScript.Shell")


def _targets(shell, which: str) -> list[Path]:
    out: list[Path] = []
    if which in ("all", "desktop"):
        desk = shell.SpecialFolders("Desktop")
        if desk:
            out.append(Path(desk) / NAME)
    if which in ("all", "startmenu"):
        programs = shell.SpecialFolders("Programs")
        if programs:
            folder = Path(programs) / "interview-copilot"
            out.append(folder / NAME)
    return out


def create(which: str = "all") -> int:
    shell = _shell()
    ico = ROOT / "assets" / "app.ico"
    icon = f"{ico},0" if ico.exists() else f"{_pythonw()},0"
    targets = _targets(shell, which)
    if not targets:
        print("[shortcut] 找不到桌面/开始菜单路径")
        return 1
    for path in targets:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            lnk = shell.CreateShortCut(str(path))
            lnk.TargetPath = _pythonw()
            lnk.Arguments = "-m src.app"
            lnk.WorkingDirectory = str(ROOT)
            lnk.IconLocation = icon
            lnk.Description = "interview-copilot · 面试实时提词浮层"
            lnk.WindowStyle = 1
            lnk.Save()
            print(f"[shortcut] {path}")
        except Exception as e:  # noqa: BLE001
            print(f"[shortcut] 失败 {path}: {e}")
            return 1
    return 0


def remove(which: str = "all") -> int:
    shell = _shell()
    n = 0
    for path in _targets(shell, which):
        try:
            if path.exists():
                path.unlink()
                n += 1
                print(f"[shortcut] 已删除 {path}")
        except OSError as e:
            print(f"[shortcut] 删除失败 {path}: {e}")
    if not n:
        print("[shortcut] 没有可删的快捷方式")
    return 0


def main(argv: list[str] | None = None) -> int:
    if os.name != "nt":
        print("[shortcut] 只支持 Windows")
        return 1
    ap = argparse.ArgumentParser(prog="make-shortcut")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--desktop", action="store_true", help="只建桌面快捷方式")
    g.add_argument("--startmenu", action="store_true", help="只建开始菜单快捷方式")
    g.add_argument("--remove", action="store_true", help="删除快捷方式")
    args = ap.parse_args(argv)

    which = "desktop" if args.desktop else ("startmenu" if args.startmenu else "all")
    return remove(which) if args.remove else create(which)


if __name__ == "__main__":
    raise SystemExit(main())