from __future__ import annotations

import json
import urllib.error
import urllib.request

from src.lan import AnswerServer, Hub, _AuthGuard


def test_hub_history_and_clear():
    hub = Hub()
    hub.set_question("Q1")
    hub.append("A1")
    hub.set_question("Q2")
    hub.append("A2")
    snap = hub.snapshot()
    assert snap["q"] == "Q2"
    assert snap["a"] == "A2"
    assert snap["hist"] == [{"q": "Q1", "a": "A1"}]
    hub.clear()
    assert hub.snapshot()["hist"] == []


def test_auth_guard_rate_limit():
    g = _AuthGuard(max_failures=3, window_s=60.0, lock_s=30.0)
    assert not g.record_fail("192.168.1.2")
    assert not g.record_fail("192.168.1.2")
    assert g.record_fail("192.168.1.2") is True
    assert g.is_blocked("192.168.1.2") is True
    g.record_ok("192.168.1.2")
    assert g.is_blocked("192.168.1.2") is False


def test_answer_server_endpoints_and_lockout():
    asked = []
    srv = AnswerServer(
        {"lan": {"enabled": True, "port": 0, "token": "GOOD99"}},
        on_ask=asked.append,
    )
    srv.auth_guard = _AuthGuard(max_failures=3, window_s=60.0, lock_s=30.0)
    srv.start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = f"http://127.0.0.1:{srv.port}"
    try:
        # 正确连接码可拿页面与状态
        with opener.open(f"{base}/GOOD99/state", timeout=2) as r:
            assert r.status == 200
            assert json.loads(r.read().decode())["q"] == ""

        # POST /ask 正常投递与空请求 400
        req = urllib.request.Request(f"{base}/GOOD99/ask", data="你好".encode("utf-8"), method="POST")
        with opener.open(req, timeout=2) as r:
            assert r.status == 200
        assert asked == ["你好"]

        req_empty = urllib.request.Request(f"{base}/GOOD99/ask", data=b"   ", method="POST")
        try:
            opener.open(req_empty, timeout=2)
            raise AssertionError("expected 400")
        except urllib.error.HTTPError as e:
            assert e.code == 400

        # 连续错误连接码触发 403 -> 429 锁定
        for expected in (403, 403, 429, 429):
            try:
                opener.open(f"{base}/WRONG1/", timeout=2)
                raise AssertionError(f"expected {expected}")
            except urllib.error.HTTPError as e:
                assert e.code == expected
    finally:
        srv.stop()
