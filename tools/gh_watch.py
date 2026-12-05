"""盯 GitHub 仓库的新 issue / PR，有新的就弹 Windows 通知。

用法：
    python -m tools.gh_watch                 # 查一次，有新东西就提醒
    python -m tools.gh_watch --repo a/b --all   # 连已经提醒过的也打印
    python -m tools.gh_watch --quiet          # 只更新状态，不弹窗（手工排查用）

不需要 token：走公开 API，一个仓库每小时 60 次额度，30 分钟一查绰绰有余。
状态文件：%LOCALAPPDATA%\\interview-copilot-gh\\seen.json（记住已经提醒过的编号）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_REPO = "lzx6133-cloud-all/interview-copilot"
UA = "interview-copilot-issue-watcher"


def state_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    d = Path(base) / "interview-copilot-gh"
    d.mkdir(parents=True, exist_ok=True)
    return d / "seen.json"


def load_seen() -> set[int]:
    try:
        raw = json.loads(state_path().read_text(encoding="utf-8"))
        return {int(x) for x in raw.get("seen", [])}
    except Exception:
        return set()


def save_seen(seen: set[int]) -> None:
    state_path().write_text(
        json.dumps({"seen": sorted(seen)[-500:]}, ensure_ascii=False), encoding="utf-8"
    )


def fetch(repo: str, per_page: int = 30) -> list[dict]:
    url = (
        f"https://api.github.com/repos/{repo}/issues"
        f"?state=all&sort=created&direction=desc&per_page={per_page}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def is_pr(item: dict) -> bool:
    return "pull_request" in item


_PS_POPUP = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$title = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:GH_POPUP_TITLE))
$body  = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:GH_POPUP_BODY))
$wa = [Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$w = 400; $h = 132
$f = New-Object Windows.Forms.Form
$f.FormBorderStyle = 'None'
$f.StartPosition = 'Manual'
$f.TopMost = $true
$f.ShowInTaskbar = $false
$f.BackColor = [Drawing.Color]::FromArgb(22, 26, 36)
$f.Size = New-Object Drawing.Size($w, $h)
$f.Location = New-Object Drawing.Point(($wa.Right - $w - 24), ($wa.Bottom - $h - 24))
$bar = New-Object Windows.Forms.Panel
$bar.BackColor = [Drawing.Color]::FromArgb(120, 190, 255)
$bar.Size = New-Object Drawing.Size(5, $h)
$f.Controls.Add($bar)
$t = New-Object Windows.Forms.Label
$t.Text = $title
$t.ForeColor = [Drawing.Color]::FromArgb(140, 200, 255)
$t.Font = New-Object Drawing.Font('Microsoft YaHei UI', 10, [Drawing.FontStyle]::Bold)
$t.AutoSize = $false
$t.Location = New-Object Drawing.Point(20, 14)
$t.Size = New-Object Drawing.Size(($w - 34), 26)
$f.Controls.Add($t)
$b = New-Object Windows.Forms.Label
$b.Text = $body
$b.ForeColor = [Drawing.Color]::White
$b.Font = New-Object Drawing.Font('Microsoft YaHei UI', 10)
$b.AutoSize = $false
$b.Location = New-Object Drawing.Point(20, 44)
$b.Size = New-Object Drawing.Size(($w - 34), ($h - 56))
$f.Controls.Add($b)
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 8000
$timer.Add_Tick({ $timer.Stop(); $f.Close() })
$f.Add_Shown({ $f.Activate(); $timer.Start(); [Console]::Beep(880, 120) })
[Windows.Forms.Application]::Run($f)
"""


def notify(title: str, text: str, seconds: int = 8) -> bool:
    """右下角弹一个自绘小窗（不依赖系统通知开关）+ 提示音；失败返回 False。"""
    import base64

    env = dict(os.environ)
    env["GH_POPUP_TITLE"] = base64.b64encode(title.encode("utf-8")).decode("ascii")
    env["GH_POPUP_BODY"] = base64.b64encode(text.encode("utf-8")).decode("ascii")
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_POPUP],
            timeout=seconds + 15,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except Exception as e:
        print(f"[gh] 弹窗失败：{e}", flush=True)
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=DEFAULT_REPO)
    ap.add_argument("--all", action="store_true", help="把已经提醒过的也打印")
    ap.add_argument("--quiet", action="store_true", help="不弹窗")
    args = ap.parse_args()

    try:
        items = fetch(args.repo)
    except urllib.error.HTTPError as e:
        print(f"[gh] HTTP {e.code}（仓库改成私有？或额度用完）", flush=True)
        return 2
    except Exception as e:
        print(f"[gh] 拉取失败：{e}", flush=True)
        return 2

    seen = load_seen()
    fresh = [x for x in items if int(x["number"]) not in seen]

    for x in reversed(fresh):
        kind = "PR" if is_pr(x) else "Issue"
        print(f"[gh] 新 {kind} #{x['number']} · {x['title']} · {x['html_url']}", flush=True)
    if args.all:
        for x in items:
            print(f"[gh] 已有 #{x['number']} · {'PR' if is_pr(x) else 'Issue'} · {x['title']}", flush=True)

    if not fresh:
        print(f"[gh] 没有新东西（共 {len(items)} 条，已提醒 {len(seen)} 条）", flush=True)
        return 0

    seen |= {int(x["number"]) for x in fresh}
    save_seen(seen)

    if args.quiet:
        return 0
    head = f"GitHub：{len(fresh)} 条新消息"
    body = "\n".join(
        f"{'PR' if is_pr(x) else 'Issue'} #{x['number']} {x['title']}" for x in fresh[:3]
    )
    if notify(head, body + ("…" if len(fresh) > 3 else "")):
        print("[gh] 已弹通知", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())