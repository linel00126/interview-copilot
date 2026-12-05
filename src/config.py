"""配置读取。支持 a.b.c 形式的点号取值。"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.yaml"
DOTENV = ROOT / ".env"
USER_SETTINGS = ROOT / "settings.json"

_dotenv_loaded = False
# 每个 Key 是从哪儿拿到的：环境变量 / .env / 注册表。界面用它告诉用户「已经自动识别了」
_ENV_ORIGIN: dict[str, str] = {}


def deep_merge(base: dict, over: dict) -> dict:
    """把 over 合并进 base（不改原对象），列表/标量直接覆盖。"""
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def save_user_settings(patch: dict) -> Path:
    """界面里改的项写到 settings.json（不碰 config.yaml 的注释）。"""
    import json

    current: dict = {}
    if USER_SETTINGS.exists():
        try:
            current = json.loads(USER_SETTINGS.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            current = {}
    nested: dict = {}
    for key, value in (patch or {}).items():
        cur = nested
        parts = str(key).split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value
    merged = deep_merge(current, nested)
    USER_SETTINGS.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return USER_SETTINGS


def clean_proxy_env() -> list[str]:
    """修掉 NO_PROXY 里的 [::1] 这类方括号条目。

    httpx 会把 `[::1]` 当「主机 + 端口」解析，直接抛
    `InvalidURL: Invalid port: ':1]'`，客户端根本建不起来。
    返回做过修改的说明行，方便打日志；重复调用无副作用。
    """
    fixed: list[str] = []
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name) or ""
        if "[" not in raw:
            continue
        keep = [x for x in raw.split(",") if "[" not in x and x.strip()]
        new = ",".join(keep) if keep else "*"
        os.environ[name] = new
        fixed.append(f"{name}: {raw} → {new}")
    return fixed


def mask_key(value: str, head: int = 6, tail: int = 4) -> str:
    """把 Key 显示成 sk-abc…3dca。太短就整串打星，别把 12 位以内的 Key 漏出去。"""
    v = (value or "").strip()
    if not v:
        return ""
    if len(v) <= head + tail + 2:
        return v[:2] + "…" + v[-2:] if len(v) > 4 else "…"
    return f"{v[:head]}…{v[-tail:]}"


def write_env(pairs: dict[str, str | None]) -> Path:
    """把 KEY=VALUE 写进项目根的 .env —— 界面里填的 Key 落到这里。

    值传 None 表示删掉这一行；空字符串表示「这次不填，别动它」。
    写完立刻覆盖进程环境变量，所以改完 Key 不用重启程序、更不用 setx。
    """
    load_dotenv()
    lines: list[str] = []
    if DOTENV.exists():
        raw = DOTENV.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
            try:
                lines = raw.decode(enc).splitlines()
                break
            except UnicodeDecodeError:
                continue
    keep: list[str] = []
    for line in lines:
        s = line.strip()
        key = s.partition("=")[0].strip() if ("=" in s and not s.startswith("#")) else ""
        if key and key in pairs:
            continue  # 这一行要重写或删掉
        keep.append(line)
    for key, val in pairs.items():
        if val is None:
            os.environ.pop(key, None)
            continue
        val = str(val).strip().strip('"').strip("'")
        if not val:
            continue  # 空 = 不改
        keep.append(f"{key}={val}")
        os.environ[key] = val  # 覆盖进程里的旧值，否则 setdefault 语义会留住老的
    body = "\n".join(x for x in keep if x is not None).strip("\n")
    DOTENV.write_text((body + "\n") if body else "", encoding="utf-8")
    return DOTENV


def load_user_settings() -> dict:
    import json

    if not USER_SETTINGS.exists():
        return {}
    try:
        data = json.loads(USER_SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_dotenv(force: bool = False) -> int:
    """把 .env 里的 KEY=VALUE 灌进进程环境（不覆盖已存在的变量）。返回读到的条数。"""
    global _dotenv_loaded
    if _dotenv_loaded and not force:
        return 0
    _dotenv_loaded = True
    if not DOTENV.exists():
        return 0
    n = 0
    try:
        raw = DOTENV.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            return 0
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if not key:
                continue
            os.environ.setdefault(key, val)
            n += 1
    except Exception:  # noqa: BLE001  一个坏文件不该让程序起不来
        return 0
    return n


def load_config(path: str | os.PathLike | None = None) -> dict:
    load_dotenv()
    p = Path(path) if path else DEFAULT_CONFIG
    if not p.exists():
        raise FileNotFoundError(f"找不到配置文件: {p}")
    with p.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError("配置文件顶层必须是字典")
    # 界面里保存的设置覆盖在 config.yaml 之上
    return deep_merge(data, load_user_settings())


def get(cfg: dict, dotted: str, default: Any = None) -> Any:
    """按 a.b.c 取值；键不存在时返回 default，键存在但值为 None 时返回 None。"""
    cur: Any = cfg
    for part in dotted.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur


def get_int(cfg: dict, dotted: str, default: int) -> int:
    v = get(cfg, dotted, default)
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def get_float(cfg: dict, dotted: str, default: float) -> float:
    v = get(cfg, dotted, default)
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def get_bool(cfg: dict, dotted: str, default: bool) -> bool:
    v = get(cfg, dotted, default)
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(v, (int, float)):
        return bool(v)
    return default


def get_str(cfg: dict, dotted: str, default: str = "") -> str:
    v = get(cfg, dotted, default)
    return default if v is None else str(v)


def get_list(cfg: dict, dotted: str, default: list | None = None) -> list:
    """取一个列表配置；字符串会按中英文逗号/空白切开，方便写不进 YAML 时用一行。"""
    v = get(cfg, dotted, default if default is not None else [])
    if v is None:
        return list(default or [])
    if isinstance(v, str):
        parts = re.split(r"[,，、\s]+", v.strip())
        return [p for p in parts if p]
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v).strip()]


def _windows_user_env(name: str) -> str:
    """从注册表读用户/系统环境变量。

    刚 setx 或装完程序时，本进程的 os.environ 还是旧的（得重开终端），
    这里直接查注册表补一次，免得用户「明明配了 Key 却报未配置」。
    """
    if os.name != "nt":
        return ""
    try:
        import winreg  # type: ignore
    except Exception:  # pragma: no cover
        return ""
    targets = (
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
    )
    for root, path in targets:
        try:
            with winreg.OpenKey(root, path) as k:
                val, _typ = winreg.QueryValueEx(k, name)
            val = str(val or "").strip()
            if val:
                return val
        except OSError:
            continue
    return ""


def _dotenv_has(name: str) -> bool:
    """只在 .env 文件里找这个 KEY=，用来区分它到底是 .env 还是系统环境变量。"""
    if not DOTENV.exists():
        return False
    try:
        raw = DOTENV.read_bytes()
    except OSError:
        return False
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        if s.partition("=")[0].strip() == name:
            return True
    return False


def env(name: str) -> str:
    load_dotenv()
    v = (os.environ.get(name) or "").strip()
    if v:
        if name not in _ENV_ORIGIN:
            _ENV_ORIGIN[name] = ".env" if _dotenv_has(name) else "环境变量"
        return v
    v = _windows_user_env(name)
    if v:  # 缓存进本进程，后面就不用每次查注册表
        os.environ[name] = v
        _ENV_ORIGIN[name] = "注册表"
    return v


def env_origin(name: str) -> str:
    """这个 Key 从哪儿读到的：环境变量 / .env / 注册表 / ""（没配）。

    界面用它显示「已经自动识别，不用再填」。
    """
    if env(name):  # 顺带把来源记进 _ENV_ORIGIN
        return _ENV_ORIGIN.get(name, "环境变量")
    return ""