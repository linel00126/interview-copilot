"""局域网答案页：手机 / 平板扫个码就能看答案，电脑屏幕上什么都可以不显示。

为什么要这一路：
浮层靠 SetWindowDisplayAffinity 让「截屏 / 录屏」拍不到，但**摄像头拍物理屏幕**是拍得到的。
把同一份答案再开一路 HTTP 推到手机上，面试时手机放桌角或支架上，
屏幕上连浮层都不用开——这才是能过双机位的形态。

设计取舍：
- 纯标准库（http.server + threading + SSE），不引入 aiohttp 之类的大依赖；
- 只监听局域网，路径里带 6 位连接码，猜不到就打不开（同一 WiFi 的人扫到码也能看，
  这是它的用途，不是漏洞）；
- 用 SSE 而不是 WebSocket：手机浏览器原生支持，断了自动重连，服务端不用维护心跳帧。

    from .lan import AnswerServer
    srv = AnswerServer(cfg, on_ask=session.ask_text)
    url = srv.start()          # http://192.168.1.7:8060/AB12CD/
    srv.hub.set_question("讲讲 GIL")
    srv.hub.append("GIL 是…")   # 流式追加
    srv.stop()
"""
from __future__ import annotations

import collections
import hmac
import json
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from . import config as C

# 去掉 0/O/1/I 这类看错的字符，方便口头/手输
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def make_token(n: int = 6) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


def lan_ip() -> str:
    """本机在局域网里的 IP。

    不查网卡列表（一堆虚拟网卡、VPN、Hyper-V 会挑错），
    而是让系统告诉我「出公网走哪张网卡」——那个地址就是同一 WiFi 下别人能连到的。
    """
    for probe in (("8.8.8.8", 80), ("223.5.5.5", 80), ("1.1.1.1", 80)):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(0.4)
            s.connect(probe)          # UDP connect 不发包，只挑路由
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            continue
        finally:
            s.close()
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


class Hub:
    """当前这一轮问题的答案 + 所有订阅者的唤醒。

    append 走的是「全量快照」而不是增量：答案就 200 来字，
    每个 token 重发一遍比让手机端自己拼、自己处理乱序要稳得多。
    """

    def __init__(self) -> None:
        self._cv = threading.Condition()
        self._seq = 0
        self._q = ""
        self._a = ""
        self._status = ""
        self._hist: collections.deque[dict] = collections.deque(maxlen=8)
        self.clients = 0
        self.updated_at = 0.0

    # ---------------------------------------------------------- 写
    def _bump(self) -> None:
        self._seq += 1
        self.updated_at = time.time()
        self._cv.notify_all()

    def _payload(self) -> dict:
        return {
            "seq": self._seq,
            "q": self._q,
            "a": self._a,
            "status": self._status,
            "hist": list(self._hist),
        }

    def snapshot(self) -> dict:
        with self._cv:
            return self._payload()

    def set_question(self, q: str) -> None:
        with self._cv:
            prev_q = self._q.strip()
            prev_a = self._a.strip()
            if prev_a:
                self._hist.append({"q": prev_q, "a": prev_a})
            self._q = (q or "").strip()
            self._a = ""
            self._bump()

    def append(self, piece: str) -> None:
        if not piece:
            return
        with self._cv:
            self._a += piece
            self._bump()

    def set_answer(self, a: str) -> None:
        with self._cv:
            self._a = a or ""
            self._bump()

    def set_status(self, s: str) -> None:
        with self._cv:
            if s == self._status:
                return
            self._status = s or ""
            self._bump()

    def clear(self) -> None:
        with self._cv:
            self._q = self._a = self._status = ""
            self._hist.clear()
            self._bump()

    # ---------------------------------------------------------- 读（给 SSE）
    def wait(self, last_seq: int, timeout: float = 15.0) -> tuple[dict | None, int]:
        """等到有新内容或超时。返回 (快照 或 None, 当前 seq)。None 表示该发心跳了。"""
        with self._cv:
            if self._seq != last_seq:
                return self._payload(), self._seq
            self._cv.wait(timeout)
            if self._seq != last_seq:
                return self._payload(), self._seq
            return None, self._seq


PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b0d12"><title>显示器</title>
<style>
:root{--bg:#0b0d12;--fg:#e9edf3;--dim:#8b95a5;--accent:#4c8dff;--card:#131722;--bd:#232a36}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;overflow-x:hidden;background:var(--bg);color:var(--fg);
font:16px/1.68 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
padding:44px 16px calc(88px + env(safe-area-inset-bottom))}
#top{position:fixed;top:0;left:0;right:0;z-index:10;display:flex;align-items:center;gap:8px;
padding:8px 12px;background:rgba(11,13,18,.92);backdrop-filter:blur(8px);border-bottom:1px solid rgba(255,255,255,.05)}
#dot{font-size:12px;color:#6c7689;margin-right:auto}
#dot.on{color:#3ecf8e}
.tbtn{background:#151a22;border:1px solid var(--bd);color:#c7d0df;border-radius:8px;
padding:4px 10px;font-size:12px;cursor:pointer}
.tbtn.hide{display:none}
#hist{display:none;margin-bottom:14px;border:1px solid var(--bd);border-radius:12px;
background:var(--card);padding:10px 12px;max-height:42vh;overflow-y:auto}
#hist.open{display:block}
.hitem{padding:8px 0;border-bottom:1px solid rgba(255,255,255,.06)}
.hitem:last-child{border-bottom:none}
.hq{font-size:12px;color:#8b95a5;margin-bottom:4px}
.ha{font-size:14px;color:#cfd7e6;white-space:pre-wrap;word-break:break-word}
#q{color:var(--dim);font-size:14px;line-height:1.55;border-left:2px solid #2a3140;
padding-left:10px;margin-bottom:14px;word-break:break-word;overflow-wrap:anywhere}
#q.hide{display:none}
#a{word-break:break-word;overflow-wrap:anywhere;font-size:18px;letter-spacing:.2px}
#a:empty::after{content:"等对方提问…";color:#39414f}
.txt{white-space:pre-wrap}
.codewrap{margin:10px 0;border:1px solid var(--bd);border-radius:10px;background:#0f131c;overflow:hidden}
.codehead{display:flex;justify-content:space-between;align-items:center;padding:5px 10px;
background:#161b28;color:#8b95a5;font-size:12px}
.cp{background:#232a3b;border:0;color:#d6deec;border-radius:6px;padding:2px 8px;font-size:11px;cursor:pointer}
pre{margin:0;padding:10px 12px;overflow-x:auto;font:13.5px/1.55 ui-monospace,SFMono-Regular,Consolas,monospace;color:#dce6f7}
code.inl{background:#181e2c;border:1px solid #273046;border-radius:5px;padding:1px 5px;
font:14px ui-monospace,SFMono-Regular,Consolas,monospace;color:#a9c7ff}
#bar{position:fixed;left:0;right:0;bottom:0;display:flex;gap:8px;
padding:10px 12px calc(10px + env(safe-area-inset-bottom));
background:linear-gradient(180deg,rgba(11,13,18,.15),var(--bg) 45%)}
#t{flex:1;min-width:0;background:#151a22;border:1px solid #232a36;border-radius:10px;
color:var(--fg);padding:10px 12px;font-size:15px;outline:none}
#t:focus{border-color:var(--accent)}
#go{background:var(--accent);border:0;border-radius:10px;color:#fff;padding:10px 16px;font-size:15px}
</style></head><body>
<div id="top">
  <span id="dot">连接中…</span>
  <button id="histBtn" class="tbtn hide" type="button">历史</button>
  <button id="copyBtn" class="tbtn hide" type="button">复制</button>
</div>
<div id="hist"></div>
<div id="q" class="hide"></div>
<div id="a"></div>
<div id="bar"><input id="t" placeholder="也可以自己打字提问" autocomplete="off">
<button id="go">问</button></div>
<script>
var T=location.pathname.replace(/\\/+$/,"");
var q=document.getElementById("q"),a=document.getElementById("a"),dot=document.getElementById("dot");
var histBox=document.getElementById("hist"),histBtn=document.getElementById("histBtn"),copyBtn=document.getElementById("copyBtn");
var lastQ="",lastA="",rawA="",histOpen=false;
function esc(s){return String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")}
function fmtInline(s){
  return esc(s).replace(/`([^`\\n]+)`/g,'<code class="inl">$1</code>').replace(/\\*\\*([^*\\n]+)\\*\\*/g,'<b>$1</b>');
}
function renderMd(txt){
  if(!txt)return "";
  var lines=String(txt).split("\\n"),out=[],buf=[],inCode=false,lang="";
  function flushText(){if(buf.length){out.push('<div class="txt">'+fmtInline(buf.join("\\n"))+'</div>');buf=[]}}
  function flushCode(){
    var code=esc(buf.join("\\n"));buf=[];
    out.push('<div class="codewrap"><div class="codehead"><span>'+(esc(lang)||"code")+'</span><button class="cp" type="button" onclick="copyCode(this)">复制</button></div><pre><code>'+code+'</code></pre></div>');
  }
  for(var i=0;i<lines.length;i++){
    var ln=lines[i],m=ln.match(/^```([^`]*)$/);
    if(m){
      if(!inCode){flushText();inCode=true;lang=(m[1]||"").trim()}
      else{flushCode();inCode=false;lang=""}
    }else{buf.push(ln)}
  }
  if(inCode)flushCode();else flushText();
  return out.join("");
}
function copyText(txt,btn){
  if(!txt)return;
  var done=function(){if(btn){var old=btn.textContent;btn.textContent="已复制";setTimeout(function(){btn.textContent=old},1000)}};
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(txt).then(done).catch(function(){})}
  else{var ta=document.createElement("textarea");ta.value=txt;document.body.appendChild(ta);ta.select();try{document.execCommand("copy");done()}catch(_){}document.body.removeChild(ta)}
}
window.copyCode=function(btn){var pre=btn.parentNode.nextElementSibling;if(pre)copyText(pre.textContent||"",btn)};
copyBtn.onclick=function(){copyText(rawA,copyBtn)};
histBtn.onclick=function(){histOpen=!histOpen;histBox.classList.toggle("open",histOpen)};
function drawHist(list){
  if(!list||!list.length){histBtn.classList.add("hide");histBox.classList.remove("open");histBox.innerHTML="";return}
  histBtn.classList.remove("hide");histBtn.textContent="历史 ("+list.length+")";
  var html="";
  for(var i=list.length-1;i>=0;i--){
    var it=list[i];
    html+='<div class="hitem"><div class="hq">#'+(i+1)+' '+esc(it.q||"")+'</div><div class="ha">'+esc(it.a||"")+'</div></div>';
  }
  histBox.innerHTML=html;
}
function draw(s){
  var newQ=(s.q||"")!==lastQ;
  if(s.q){q.textContent=s.q;q.classList.remove("hide")}else{q.textContent="";q.classList.add("hide")}
  if(typeof s.a==="string"&&s.a!==lastA){
    rawA=s.a;lastA=s.a;
    a.innerHTML=renderMd(s.a);
    copyBtn.classList.toggle("hide",!s.a);
  }
  if(Array.isArray(s.hist))drawHist(s.hist);
  if(s.status&&!s.q&&!s.a)dot.textContent=s.status;
  if(newQ){lastQ=s.q||"";window.scrollTo(0,0)}
}
var es=new EventSource(T+"/events");
es.onopen=function(){dot.textContent="已连接";dot.classList.add("on")};
es.onerror=function(){dot.textContent="重连中…";dot.classList.remove("on")};
es.onmessage=function(e){try{draw(JSON.parse(e.data))}catch(_){}};
function ask(){
  var v=document.getElementById("t").value.trim();if(!v)return;
  fetch(T+"/ask",{method:"POST",headers:{"Content-Type":"text/plain;charset=utf-8"},body:v});
  document.getElementById("t").value="";
}
document.getElementById("go").onclick=ask;
document.getElementById("t").addEventListener("keydown",function(e){if(e.key==="Enter")ask()});
</script></body></html>
"""

DENY = b"<!doctype html><meta charset=utf-8><body style='background:#0b0d12;color:#8b95a5;font:15px sans-serif;padding:28px'>\xe9\x9c\x80\xe8\xa6\x81\xe8\xbf\x9e\xe6\x8e\xa5\xe7\xa0\x81\xe3\x80\x82<br><br>\xe8\xaf\xb7\xe6\x89\xab\xe6\x8f\x8f\xe6\xa1\x8c\xe9\x9d\xa2\xe4\xb8\x8a\xe7\x9a\x84\xe4\xba\x8c\xe7\xbb\xb4\xe7\xa0\x81\xef\xbc\x8c\xe6\x88\x96\xe6\x89\x8b\xe8\xbe\x93\xe5\xae\x8c\xe6\x95\xb4\xe5\x9c\xb0\xe5\x9d\x80\xe3\x80\x82</body>"
TOO_MANY = b"<!doctype html><meta charset=utf-8><body style='background:#0b0d12;color:#f59e0b;font:15px sans-serif;padding:28px'>\xe8\xbf\x9e\xe6\x8e\xa5\xe7\xa0\x81\xe9\x94\x99\xe8\xaf\xaf\xe6\xac\xa1\xe6\x95\xb0\xe8\xbf\x87\xe5\xa4\x9a\xef\xbc\x8c\xe8\xaf\xb7\xe7\xa8\x8d\xe5\x90\x8e\xe5\x86\x8d\xe8\xaf\x95\xe3\x80\x82</body>"


class _AuthGuard:
    """按来访 IP 限制错误连接码频率，防止同一局域网下暴力猜码。"""

    def __init__(self, max_failures: int = 10, window_s: float = 60.0, lock_s: float = 60.0) -> None:
        self.max_failures = max(1, int(max_failures))
        self.window_s = float(window_s)
        self.lock_s = float(lock_s)
        self._lock = threading.Lock()
        self._fails: dict[str, list[float]] = {}
        self._blocked_until: dict[str, float] = {}

    def is_blocked(self, ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            until = self._blocked_until.get(ip, 0.0)
            if until > now:
                return True
            self._blocked_until.pop(ip, None)
            return False

    def record_fail(self, ip: str) -> bool:
        """记录一次失败；若触发锁定返回 True。"""
        now = time.monotonic()
        with self._lock:
            hist = [t for t in self._fails.get(ip, []) if now - t <= self.window_s]
            hist.append(now)
            self._fails[ip] = hist
            if len(hist) >= self.max_failures:
                self._blocked_until[ip] = now + self.lock_s
                self._fails.pop(ip, None)
                return True
            return False

    def record_ok(self, ip: str) -> None:
        with self._lock:
            self._fails.pop(ip, None)
            self._blocked_until.pop(ip, None)


class _Handler(BaseHTTPRequestHandler):
    """每个请求一个线程；hub / token / on_ask 挂在类上（服务实例化时注入）。"""

    server_version = "IC/1.0"
    hub: Hub = None            # type: ignore[assignment]
    token: str = ""
    on_ask: Callable[[str], None] | None = None
    auth_guard: _AuthGuard | None = None
    quiet: bool = True

    # ---------------------------------------------------------- 工具
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if not self.quiet:
            print(f"[lan] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if code == 429 and self.auth_guard is not None:
            self.send_header("Retry-After", str(int(self.auth_guard.lock_s)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _split(self) -> tuple[str, str]:
        path = (self.path or "/").split("?", 1)[0]
        parts = [p for p in path.split("/") if p]
        return (parts[0] if parts else ""), "/".join(parts[1:])

    def _check_auth(self, code: str) -> bool:
        ip = self.client_address[0] if self.client_address else ""
        guard = self.auth_guard
        if guard is not None and ip and guard.is_blocked(ip):
            self._send(429, TOO_MANY, "text/html; charset=utf-8")
            return False
        if hmac.compare_digest(code, self.token):
            if guard is not None and ip:
                guard.record_ok(ip)
            return True
        if guard is not None and ip and code != "favicon.ico":
            if guard.record_fail(ip):
                self._send(429, TOO_MANY, "text/html; charset=utf-8")
                return False
        self._send(403, DENY, "text/html; charset=utf-8")
        return False

    # ---------------------------------------------------------- 路由
    def do_GET(self) -> None:  # noqa: N802
        code, rest = self._split()
        if code == "favicon.ico" and not rest:
            self._send(204, b"", "image/x-icon")
            return
        if not self._check_auth(code):
            return
        if rest in ("", "/"):
            self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        elif rest == "events":
            self._stream()
        elif rest == "state":
            body = json.dumps(self.hub.snapshot(), ensure_ascii=False).encode("utf-8")
            self._send(200, body, "application/json; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        code, rest = self._split()
        if not self._check_auth(code):
            return
        if rest != "ask":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 8192)
        except ValueError:
            n = 0
        raw = self.rfile.read(n) if n else b""
        text = raw.decode("utf-8", "replace").strip()
        if not text:
            self._send(400, b"empty", "text/plain; charset=utf-8")
            return
        if self.on_ask:
            try:
                self.on_ask(text)
            except Exception as e:  # noqa: BLE001
                print(f"[lan] 手机提问处理失败: {e}", flush=True)
        self._send(200, b'{"ok":true}', "application/json; charset=utf-8")

    def _stream(self) -> None:
        """SSE：一问一答的完整快照推给手机。HTTP/1.0 + 无 Content-Length = 关闭为止的流。"""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        hub = self.hub
        with hub._cv:  # noqa: SLF001  订阅计数只做展示
            hub.clients += 1
        seq = -1
        try:
            self.wfile.write(b"retry: 1500\n: hi\n\n")
            self.wfile.flush()
            while True:
                data, seq = hub.wait(seq, timeout=12.0)
                if data is None:
                    self.wfile.write(b": ping\n\n")
                else:
                    payload = json.dumps(data, ensure_ascii=False)
                    self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError, AttributeError):
            pass
        finally:
            with hub._cv:  # noqa: SLF001
                hub.clients = max(0, hub.clients - 1)


class AnswerServer:
    def __init__(
        self,
        cfg: dict,
        on_ask: Callable[[str], None] | None = None,
        status: Callable[[str], None] | None = None,
    ) -> None:
        self.cfg = cfg
        self.on_ask = on_ask
        self.status = status or (lambda _m: None)
        self.hub = Hub()
        self.token = C.get_str(cfg, "lan.token", "").strip() or make_token()
        self.port = max(0, C.get_int(cfg, "lan.port", 8060))
        self.enabled = C.get_bool(cfg, "lan.enabled", True)
        self.auth_guard = _AuthGuard()
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.ip = lan_ip()

    # ---------------------------------------------------------- 生命周期
    def start(self) -> str:
        """起服务，返回手机能直接打开的地址；失败返回空串（不影响主程序）。"""
        if not self.enabled:
            return ""
        if self._srv is not None:
            return self.url
        handler = type(
            "BoundHandler",
            (_Handler,),
            {
                "hub": self.hub,
                "token": self.token,
                "auth_guard": self.auth_guard,
                # 必须包成 staticmethod：直接赋值给类属性会被当成方法，
                # 调用时自动塞一个 self 进去，变成「参数多了 1 个」
                "on_ask": staticmethod(self.on_ask) if self.on_ask else None,
            },
        )
        last_err: Exception | None = None
        # 端口被占就往上试几个；都不行让系统随便给一个
        for port in [self.port + i for i in range(10)] + [0]:
            try:
                self._srv = ThreadingHTTPServer(("0.0.0.0", port), handler)
                break
            except OSError as e:
                last_err = e
                self._srv = None
        if self._srv is None:
            print(f"[lan] 启动失败：{last_err}", flush=True)
            return ""
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(
            target=self._srv.serve_forever, name="lan-http", daemon=True
        )
        self._thread.start()
        print(f"[lan] 答案页已开：{self.url}（连接码 {self.token}）", flush=True)
        return self.url

    def stop(self) -> None:
        srv, self._srv = self._srv, None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass
        self._thread = None

    @property
    def running(self) -> bool:
        return self._srv is not None

    @property
    def url(self) -> str:
        return f"http://{self.ip}:{self.port}/{self.token}/"

    @property
    def short(self) -> str:
        return f"{self.ip}:{self.port} · 码 {self.token}"

    def clients(self) -> int:
        return int(self.hub.clients)

    # ---------------------------------------------------------- 便捷写入
    def set_question(self, q: str) -> None:
        self.hub.set_question(q)

    def append(self, piece: str) -> None:
        self.hub.append(piece)

    def set_status(self, s: str) -> None:
        self.hub.set_status(s)

    def clear(self) -> None:
        self.hub.clear()