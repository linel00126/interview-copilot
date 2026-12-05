"""直连公共 DNS 的极简解析器 + getaddrinfo 加速（抄 zt-interview 的 fast-dns 思路）。

为什么需要：Node/Python 默认走系统解析器（dns.lookup / getaddrinfo）。如果本机 DNS
配成了不可达的地址（很常见：8.8.8.8、114.114.114.114 在某些网络里被墙），第一次解析
api.deepseek.com 会一直等到超时，表现为「第一次答题卡十几秒，之后就正常」。

做法：自己发 UDP A 查询给 223.5.5.5 这类国内公共 DNS，结果按 TTL 缓存；
全部失败就回退系统解析器 —— 换个网络（比如公司内网只放行内网 DNS）也不会连不上。

只拦截「已经解析成功的域名」，其余一律原样交给系统，改坏了也能退回去。
"""
from __future__ import annotations

import random
import socket
import struct
import threading
import time

DEFAULT_SERVERS = ("223.5.5.5", "119.29.29.29", "180.76.76.76")
DEFAULT_TTL = 300.0
DEFAULT_TIMEOUT = 1.5


def _build_query(host: str, qid: int) -> bytes:
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode("idna") for p in host.rstrip(".").split("."))
    return header + qname + b"\x00" + struct.pack(">HH", 1, 1)


def _skip_name(data: bytes, offset: int) -> int:
    """跳过（可能带压缩指针的）域名，返回下一个字段的偏移。"""
    while offset < len(data):
        length = data[offset]
        if length == 0:
            return offset + 1
        if length & 0xC0 == 0xC0:  # 压缩指针：两字节结束
            return offset + 2
        offset += 1 + length
    return offset


def _parse_answers(data: bytes, qid: int) -> list[str]:
    if len(data) < 12:
        return []
    rid, flags, qd, an = struct.unpack(">HHHH", data[:8])
    if rid != qid or not (flags & 0x8000) or (flags & 0x000F) != 0:
        return []
    offset = 12
    for _ in range(qd):
        offset = _skip_name(data, offset) + 4
    ips: list[str] = []
    for _ in range(an):
        offset = _skip_name(data, offset)
        if offset + 10 > len(data):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", data[offset : offset + 10])
        offset += 10
        if rtype == 1 and rdlen == 4 and offset + 4 <= len(data):
            ips.append(socket.inet_ntoa(data[offset : offset + 4]))
        offset += rdlen
    return ips


def query_a(host: str, server: str, timeout: float = DEFAULT_TIMEOUT) -> list[str]:
    qid = random.randint(0, 0xFFFF)
    packet = _build_query(host, qid)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.sendto(packet, (server, 53))
        while True:
            data, addr = s.recvfrom(2048)
            if addr[0] != server:
                continue
            return _parse_answers(data, qid)


class FastDNS:
    def __init__(
        self,
        servers: tuple[str, ...] = DEFAULT_SERVERS,
        ttl: float = DEFAULT_TTL,
        timeout: float = DEFAULT_TIMEOUT,
        on_fallback=None,
    ) -> None:
        self.servers = tuple(servers) or DEFAULT_SERVERS
        self.ttl = ttl
        self.timeout = timeout
        self.on_fallback = on_fallback or (lambda _msg: None)
        self._cache: dict[str, tuple[list[str], float]] = {}
        self._lock = threading.Lock()
        self._dead = False
        self._installed = False
        self._orig = None
        self.last_ms: float = 0.0

    # ---------------------------------------------------------- 解析
    def resolve(self, host: str) -> list[str] | None:
        host = (host or "").strip().lower()
        if not host or self._dead:
            return None
        try:
            socket.inet_aton(host)  # 已经是 IP
            return [host]
        except OSError:
            pass

        with self._lock:
            hit = self._cache.get(host)
            if hit and time.time() - hit[1] < self.ttl:
                return hit[0]

        t0 = time.time()
        for server in self.servers:
            try:
                ips = query_a(host, server, self.timeout)
            except (socket.timeout, OSError):
                continue
            if ips:
                self.last_ms = (time.time() - t0) * 1000
                with self._lock:
                    self._cache[host] = (ips, time.time())
                return ips

        self.last_ms = (time.time() - t0) * 1000
        self.on_fallback(f"自定义 DNS {','.join(self.servers)} 都没响应，回退系统解析（可能较慢）")
        return None


    # ---------------------------------------------------------- 接管 getaddrinfo
    def install(self) -> "FastDNS":
        if self._installed:
            return self
        self._installed = True
        self._orig = socket.getaddrinfo

        def _patched(host, port, family=0, type=0, proto=0, flags=0):  # noqa: A002
            try:
                if not isinstance(host, str) or family not in (0, socket.AF_INET):
                    return self._orig(host, port, family, type, proto, flags)
                ips = self.resolve(host)
                if not ips:
                    return self._orig(host, port, family, type, proto, flags)
                out = []
                for ip in ips:
                    sockaddr = (ip, port) if port else (ip, 0)
                    out.append((socket.AF_INET, socket.SOCK_STREAM if not type else type,
                                proto or socket.IPPROTO_TCP, "", sockaddr))
                    out.append((socket.AF_INET, socket.SOCK_DGRAM, proto or socket.IPPROTO_UDP, "", sockaddr))
                return out if out else self._orig(host, port, family, type, proto, flags)
            except Exception:  # noqa: BLE001  兜底绝不能把网络搞坏
                return self._orig(host, port, family, type, proto, flags)

        socket.getaddrinfo = _patched  # type: ignore[assignment]
        return self



def install_from_config(cfg: dict, status=None) -> FastDNS | None:
    """按 config.network 里的开关装上；关着就返回 None。"""
    from . import config as C

    if not C.get_bool(cfg, "network.fast_dns", True):
        return None
    servers = C.get(cfg, "network.dns_servers") or list(DEFAULT_SERVERS)
    dns = FastDNS(
        servers=tuple(str(s) for s in servers),
        ttl=C.get_float(cfg, "network.dns_ttl_s", DEFAULT_TTL),
        timeout=C.get_float(cfg, "network.dns_timeout_s", DEFAULT_TIMEOUT),
        on_fallback=(status or (lambda _m: None)),
    )
    dns.install()
    return dns
