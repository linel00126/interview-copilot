"""测一下哪个 pip 源在你家网络最快，挑最快的那个装依赖。

用法（在项目根目录的命令行里）：
    python -m tools.pick_mirror            # 只测速、打印最快的那条命令
    python -m tools.pick_mirror --install   # 测完直接用它装 requirements.txt
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urljoin

MIRRORS = [
    ("清华", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里", "https://mirrors.aliyun.com/pypi/simple"),
    ("腾讯", "https://mirrors.cloud.tencent.com/pypi/simple"),
    ("华为", "https://repo.huaweicloud.com/repository/pypi/simple"),
    ("官方", "https://pypi.org/simple"),
]

# 拿一个真实的大包来测：PyQt6-Qt6 的首页里有 79MB 的 wheel 链接
PROBE_PKG = "pyqt6-qt6"


def _file_url(index: str) -> str:
    """在索引页里找到该包最大那个 wheel 的下载地址。"""
    page = index.rstrip("/") + "/" + PROBE_PKG + "/"
    with urllib.request.urlopen(page, timeout=20) as r:
        html = r.read().decode("utf-8", "replace")
    best, best_size = "", 0
    for chunk in html.split('href="')[1:]:
        url = chunk.split('"')[0]
        if not url.endswith(".whl"):
            continue
        size = 0
        for tok in chunk.split(">"):
            if "MB" in tok or "kB" in tok:
                num = "".join(c for c in tok if c.isdigit() or c == ".")[:6]
                try:
                    size = float(num) * (1024 if "MB" in tok else 1)
                except ValueError:
                    size = 0
                break
        if size > best_size:
            best, best_size = url, size
    return urljoin(page, best) if best else ""


def speed(url: str, seconds: float = 4.0) -> float:
    """下载 seconds 秒，返回 KB/s。"""
    req = urllib.request.Request(url, headers={"Range": "bytes=0-3145727"})
    got, t0 = 0, time.time()
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            while time.time() - t0 < seconds:
                buf = r.read(65536)
                if not buf:
                    break
                got += len(buf)
    except Exception:  # noqa: BLE001
        return 0.0
    dt = max(0.2, time.time() - t0)
    return got / 1024.0 / dt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true", help="测完直接用最快的源装 requirements.txt")
    args = ap.parse_args()

    print("正在测速（每个源约 4 秒）…\n")
    rows = []
    for name, index in MIRRORS:
        try:
            url = _file_url(index)
        except Exception as e:  # noqa: BLE001
            print(f"  {name:4} 索引打不开：{type(e).__name__}")
            rows.append((0.0, name, index))
            continue
        if not url:
            print(f"  {name:4} 索引里没找到 {PROBE_PKG} 的 wheel")
            rows.append((0.0, name, index))
            continue
        kb = speed(url)
        print(f"  {name:4} {kb:8.0f} KB/s")
        rows.append((kb, name, index))
    rows.sort(reverse=True)
    best_kb, best_name, best_index = rows[0]
    print(f"\n最快的源：{best_name}　{best_kb:.0f} KB/s")
    cmd = (f'{sys.executable} -m pip install --disable-pip-version-check '
           f'--timeout 60 --retries 5 -i {best_index} -r requirements.txt')
    print("\n用这条命令装：\n  " + cmd)
    if args.install and best_kb > 0:
        print()
        subprocess.run(cmd, shell=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
