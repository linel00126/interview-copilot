from __future__ import annotations

import socket
import struct

from src.fastdns import FastDNS, _build_query, _parse_answers


def test_build_query_and_parse_compressed_answer():
    pkt = _build_query("api.deepseek.com", 0x1234)
    qid, flags, qd, an = struct.unpack(">HHHH", pkt[:8])
    assert qid == 0x1234 and qd == 1 and an == 0
    assert flags == 0x0100

    # 构造带压缩指针 0xC00C 的 A 记录响应包
    question = pkt[12:]
    header = struct.pack(">HHHHHH", 0x1234, 0x8180, 1, 1, 0, 0)
    answer = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton("1.2.3.4")
    ips = _parse_answers(header + question + answer, 0x1234)
    assert ips == ["1.2.3.4"]
    assert _parse_answers(header + question + answer, 0x9999) == []


def test_fastdns_cache_and_fallback(monkeypatch):
    calls = []
    fallbacks = []
    dns = FastDNS(servers=("223.5.5.5",), ttl=60.0, timeout=0.2, on_fallback=fallbacks.append)

    def ok_query(host, server, timeout):
        calls.append((host, server))
        return ["10.0.0.1"]

    monkeypatch.setattr("src.fastdns.query_a", ok_query)
    assert dns.resolve("127.0.0.1") == ["127.0.0.1"]
    assert dns.resolve("api.example.com") == ["10.0.0.1"]
    assert dns.resolve("api.example.com") == ["10.0.0.1"]
    assert len(calls) == 1  # 第二次走缓存

    def fail_query(host, server, timeout):
        raise OSError("network unreachable")

    monkeypatch.setattr("src.fastdns.query_a", fail_query)
    assert dns.resolve("uncached.example.com") is None
    assert len(fallbacks) == 1
