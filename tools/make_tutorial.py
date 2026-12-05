"""生成买家看的图文教程：docs/使用教程.html + docs/使用教程.pdf

图片会 base64 内嵌进 HTML，所以这一个文件发给买家就能自己打开看（不依赖图片目录）。
PDF 用本机 Chrome/Edge 无头打印，不需要额外装东西。

跑法：python -m tools.make_tutorial
前置：先跑 python -m tools.shot_tutorial 生成 build/tut_*.png
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DOCS = ROOT / "docs"

BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

FIG_NO = {"n": 0}


CROP = {"phone_page.png": (0, 0, 504, 512)}   # 手机页下半截是空白，教程里裁掉


def fig(name: str, caption: str, width: str = "100%") -> str:
    p = BUILD / name
    if not p.exists():
        return f'<p class="miss">［缺图 {name}］</p>'
    raw = p.read_bytes()
    if name in CROP:
        try:
            import io as _io

            from PIL import Image

            im = Image.open(_io.BytesIO(raw)).convert("RGB").crop(CROP[name])
            buf = _io.BytesIO()
            im.save(buf, "PNG")
            raw = buf.getvalue()
        except Exception:
            pass
    b64 = base64.b64encode(raw).decode()
    FIG_NO["n"] += 1
    return (
        f'<figure><img src="data:image/png;base64,{b64}" style="width:{width}">'
        f'<figcaption>图 {FIG_NO["n"]} · {caption}</figcaption></figure>'
    )


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#1a1d24;
 font:15px/1.75 "Microsoft YaHei","PingFang SC",-apple-system,sans-serif}
.page{max-width:860px;margin:0 auto;padding:48px 56px 64px}
h1{font-size:30px;line-height:1.3;margin:0 0 8px;letter-spacing:-.4px}
h2{font-size:22px;margin:0 0 6px;padding-top:6px;letter-spacing:-.3px}
h3{font-size:16px;margin:22px 0 6px}
.sub{color:#6b7280;font-size:14px;margin:0 0 26px}
.chapter{page-break-before:always;padding-top:4px}
.chapter:first-of-type{page-break-before:auto}
.no{display:inline-block;min-width:34px;height:34px;line-height:34px;text-align:center;
 border-radius:9px;background:#2563eb;color:#fff;font-size:15px;font-weight:700;
 margin-right:10px;vertical-align:2px}
p{margin:8px 0}
ul,ol{margin:8px 0 8px 22px;padding:0}
li{margin:5px 0}
figure{margin:20px 0;page-break-inside:avoid}
figure img{display:block;border:1px solid #e5e7eb;border-radius:10px;
 box-shadow:0 6px 18px rgba(15,23,42,.08)}
figcaption{color:#6b7280;font-size:13px;margin-top:8px;text-align:center}
.phone{max-width:300px}
table{width:100%;border-collapse:collapse;margin:14px 0;font-size:14px}
th,td{border:1px solid #e5e7eb;padding:8px 10px;text-align:left;vertical-align:top}
th{background:#f8fafc;font-weight:600}
td code,p code,li code{background:#f1f5f9;border-radius:4px;padding:1px 5px;
 font-family:Consolas,Menlo,monospace;font-size:13px;color:#0f172a}
pre{background:#0f172a;color:#e2e8f0;padding:14px 16px;border-radius:10px;
 overflow-x:auto;font:13px/1.65 Consolas,Menlo,monospace;margin:12px 0}
pre .c{color:#7c8da6}
.tip,.warn,.stop{border-radius:10px;padding:12px 16px;margin:14px 0;font-size:14px;page-break-inside:avoid;line-height:1.7}
.tip{background:#eff6ff;border:1px solid #bfdbfe}
.warn{background:#fff7ed;border:1px solid #fed7aa}
.stop{background:#fef2f2;border:1px solid #fecaca}
.tip b,.warn b,.stop b{display:block;margin-bottom:2px}
.toc{background:#f8fafc;border:1px solid #e5e7eb;border-radius:12px;padding:18px 22px;margin:26px 0}
.toc ol{margin:6px 0 0 20px}
.toc a{color:#1d4ed8;text-decoration:none}
.hero{background:linear-gradient(135deg,#0f172a,#1e3a8a);color:#fff;border-radius:14px;
 padding:26px 30px;margin:0 0 26px}
.hero h1{color:#fff}
.hero .sub{color:#c7d2fe;margin-bottom:0}
.kpi{display:flex;gap:10px;margin:4px 0 0}
.kpi div{flex:1;background:rgba(255,255,255,.1);border-radius:10px;padding:10px 12px;text-align:center}
.kpi b{display:block;font-size:19px;line-height:1.3}
.kpi span{font-size:12px;color:#c7d2fe}
.kbd{display:inline-block;white-space:nowrap;border:1px solid #cbd5e1;border-bottom-width:2px;
 border-radius:6px;padding:0 6px;font:12.5px/1.85 Consolas,monospace;background:#f8fafc;color:#0f172a}
.hk{white-space:nowrap}
.foot{margin-top:34px;padding-top:16px;border-top:1px solid #e5e7eb;color:#6b7280;font-size:13px}
@media print{.page{padding:0 8mm}figure img{box-shadow:none}}
"""


def build_html() -> str:
    parts: list[str] = []
    A = parts.append

    A(f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
      f'<title>面试副驾 · 使用教程</title><style>{CSS}</style></head><body><div class="page">')

    # ---------------- 封面
    A('<div class="hero"><h1>面试副驾 · 使用教程 <span style="font-size:15px;'
      'vertical-align:middle;background:rgba(255,255,255,.16);padding:3px 9px;'
      'border-radius:20px">v1.5</span></h1>'
      '<p class="sub">听题 → 实时答案 → 共享屏幕里看不见</p>'
      '<div class="kpi">'
      '<div><b>0.7s</b><span>说完到出字（云端）</span></div>'
      '<div><b>1 字</b><span>8 题错字（云端）</span></div>'
      '<div><b>0.4 元</b><span>一场识别成本</span></div>'
      '<div><b>双机位</b><span>也能过</span></div>'
      '</div></div>')

    A('<p>这份教程按「第一次用」的顺序写：装好 → 配好 → 跑起来 → 用顺手。'
      '每一步都有截图，照着点就行。全程不联网也能看懂，只有配 Key 和下载模型那两步需要网络。</p>')

    A('<div class="toc"><b>目录</b><ol>'
      '<li><a href="#c1">安装：双击两个文件</a></li>'
      '<li><a href="#c2">第一次配置：Key、设备、资料</a></li>'
      '<li><a href="#c3">开播：六行检查全绿再按开始</a></li>'
      '<li><a href="#c4">浮层怎么看</a></li>'
      '<li><a href="#c5">双机位：手机扫码看答案</a></li>'
      '<li><a href="#c6">读屏解题：笔试和截图题</a></li>'
      '<li><a href="#c7">剪贴板：题目是打字发来的</a></li>'
      '<li><a href="#c8">托盘伪装与隐藏</a></li>'
      '<li><a href="#c9">热键全表</a></li>'
      '<li><a href="#c10">记录与复盘</a></li>'
      '<li><a href="#c11">出问题怎么办</a></li>'
      '</ol></div>')

    # ---------------- 1 安装
    A('<div class="chapter" id="c1"><h2><span class="no">1</span>安装：双击两个文件</h2>')
    A('<p class="sub">需要 Windows 10 / 11，8G 内存起，不需要显卡。</p>')
    A('<h3>1.1 放到合适的位置</h3>')
    A('<p>把压缩包解压到 <code>D:\\interview-copilot</code>（或任意盘符根目录下一层）。三个别踩的坑：</p>')
    A('<ul><li>别放 <code>C:\\Program Files</code> —— 保存设置会被权限拦。</li>'
      '<li>别放桌面 / OneDrive 同步目录 —— 464MB 识别模型会被同步上云。</li>'
      '<li>路径别有中文和空格。</li></ul>')
    A('<h3>1.2 先装依赖（install.bat）</h3>')
    A('<p>双击 <code>install.bat</code>，它会自动做完 7 件事，屏幕上有进度：</p>')
    A('<pre>[1/7] 检查 Python\n[2/7] 安装依赖（9 个包，约 2 分钟）\n'
      '[3/7] 下载识别模型（约 464MB，走国内镜像，3~8 分钟）\n'
      '[4/7] 配置密钥\n[5/7] 生成图标\n[6/7] 创建桌面快捷方式\n[7/7] 自检</pre>')
    A('<div class="warn"><b>第 3 步最容易卡</b>'
      '国内直连 HuggingFace 会超时，脚本已经用镜像源（<code>HF_ENDPOINT</code>）。'
      '如果进度条一直 0%，关掉窗口重跑一次 <code>install.bat</code>，已下载的分片会续传；'
      '还不行就换手机热点。</div>')
    A('<div class="stop"><b>公司电脑装不上？</b>'
      '没有管理员权限时，Python 装不了、注册表写不了、杀软还会拦文件。'
      '这种情况请换一台自己的电脑，别硬折腾。</div>')

    A('<h3>1.3 再启动（start.bat 或桌面图标）</h3>')
    A('<p>双击桌面上的图标，或目录里的 <code>start.bat</code>。'
      '注意：<b>不会弹黑框</b>，启动后托盘里出现一个小图标，主窗口打开。</p>')
    A('<div class="tip"><b>为什么没有控制台窗口</b>'
      '它用 pythonw 静默运行，日志写到 <code>logs\\app.log</code>，界面里的「运行日志」页也能看。'
      '想看实时滚动就用 <code>debug.bat</code>。</div>')
    A('</div>')

    # ---------------- 2 配置
    A('<div class="chapter" id="c2"><h2><span class="no">2</span>第一次配置：Key、设备、资料</h2>')
    A(fig("tut_04_settings.png", "设置页：大模型 / 识别（可切本地或云端）/ 读屏·手机·剪贴板 / 界面 / 隐私"))
    A('<h3>2.1 大模型 Key（必填，一次就好，不用命令行）</h3>')
    A('<p>去 <code>platform.deepseek.com</code> 注册、充 10 块钱（够用很久）、创建 API Key，'
      '然后回到 <b>设置 → 大模型</b>，把 Key 直接粘进 <code>Key</code> 那一行，点右下角<b>保存设置</b>。</p>')
    A('<p>保存时它会被写进项目根的 <code>.env</code>（明文，只在这台电脑上），'
      '并<b>当场热加载</b>到正在跑的会话——不用重启程序，更不用敲 <code>setx</code>。'
      'Key 那行随后变成绿色的 <code>Key：已配置 sk-abc…3dca</code>，中间打码，不会回显整串。</p>')
    A('<div class="tip"><b>保存成功的标志</b>'
      '点保存后屏幕上方会弹一个 1 秒的小窗写「保存成功」——它不抢焦点、也不在共享画面里'
      '（同样带采集排除），看到它就说明已经写盘、正在跑的会话也换好后端了。</div>')
    A('<div class="tip"><b>想换 Key 就再填一次</b>'
      '输入框留空表示"不改"；填了新值点保存就覆盖旧的。程序读 Key 的顺序是：'
      '环境变量 → 项目根 <code>.env</code> → 系统用户变量，所以界面上填的优先于一切。</div>')
    A('<h3>2.2 识别：云端还是本地</h3>')
    A('<p>默认是「自动」：<b>填了云端 Key 就走云端（更准），没填就走本地（离线免费）</b>。'
      '默认云端是 <b>OpenAI 的 <code>gpt-4o-mini-transcribe</code></b>——中文口语比本地 '
      '<code>whisper-small</code> 强一大截，而且吃 prompt，热词表能直接喂进去。</p>')
    A('<p>三样东西都能在界面上改，<b>不用命令行</b>：<code>来源</code>（自动/只用本地/只用云端）、'
      '<code>云端模型</code>、<code>地址（Base URL）</code>、<code>Key</code>。填完点 <b>测一下</b>，'
      '它会拿 1 秒静音真打一次接口，通了再点保存。</p>')
    A('<div class="tip"><b>地址不限于 OpenAI 官方，模型名也能手打</b>'
      '国内中转站、自建 one-api、任何 OpenAI 兼容网关都能用：地址填平台给的 <code>…/v1</code>，'
      '模型名照平台文档写（<code>whisper-1</code>、<code>FunAudioLLM/SenseVoiceSmall</code>、平台自命名的都认）。'
      '网关不认 <code>response_format</code>/<code>language</code>/<code>prompt</code> 并回 400 时，'
      '程序会自动降一级只发 <code>file</code>+<code>model</code> 重试并记住，不用你改配置。</div>')
    A('<div class="tip"><b>阿里百炼的 <code>qwen3-asr-flash</code> 走的是另一条接口</b>'
      '百炼的 OpenAI 兼容端点<b>没有</b> <code>/audio/transcriptions</code>（实测官方和转发都回 404），'
      '它的语音识别在 <code>POST /chat/completions</code> 里，音频当 <code>input_audio</code> 塞进消息。'
      '程序按模型名自动选通道：<code>qwen*-asr</code> / <code>*asr-flash</code> 走 chat，其余走原生接口；'
      '也能在 <code>asr.cloud.api</code> 手填 <code>chat</code> / <code>transcribe</code> 强制。'
      '实测 0.66~0.73 秒/段、<b>约 0.8 元/小时</b>，比本地 small 准得多。</div>')
    A('<div class="tip"><b>Key 会自动认出系统里已有的</b>'
      '如果这台电脑的环境变量（或项目根 <code>.env</code>、系统用户变量）里已经有 '
      '<code>OPENAI_API_KEY</code>，启动时就自动用上，Key 框留空即可——框里会写 '
      '<code>已自动识别 sk-abc…3dca（来自注册表）· 不用填</code>。</div>')
    A('<table><tr><th>你想干的事</th><th>界面上怎么填</th></tr>'
      '<tr><td>直连 OpenAI</td><td>地址 <code>https://api.openai.com/v1</code>，模型 <code>gpt-4o-mini-transcribe</code></td></tr>'
      '<tr><td><b>阿里百炼（最快最省）</b></td><td>地址 <code>https://dashscope.aliyuncs.com/compatible-mode/v1</code>，模型 <code>qwen3-asr-flash</code>，Key 用百炼的（<code>DASHSCOPE_API_KEY</code>）</td></tr>'
      '<tr><td>想更准（贵一点）</td><td>模型换 <code>gpt-4o-transcribe</code></td></tr>'
      '<tr><td>走中转站 / 自建网关</td><td>地址填中转给你的 <code>https://xxx/v1</code>，Key 填中转给的</td></tr>'
      '<tr><td>完全离线</td><td>来源选「只用本地」</td></tr></table>'
      '<table><tr><th>来源</th><th>什么时候用</th></tr>'
      '<tr><td>自动（默认）</td><td>填了 Key 用云端，没填用本地。云端报错自动退回本地，不影响面试</td></tr>'
      '<tr><td>只用本地</td><td>不能联网、或不想让声音出本机</td></tr>'
      '<tr><td>只用云端</td><td>本地电脑太弱（跑 whisper 卡），或追求最准</td></tr></table>')
    A('<div class="warn"><b>云端也会"不准"的三种情况</b>'
      '① 采集错设备：把「输出设备」从自动锁到会议软件实际在用的那个喇叭；'
      '② 术语被听成同音字：把 <code>asr.local.hotwords</code> 换成你岗位的术语表；'
      '③ <b>国内直连 api.openai.com 常常超时</b>（实测 4.5 秒才报 ConnectTimeout）——'
      '这时日志会写「云端连不上」，整场自动改用本地，不再反复等；想用云端就填中转地址。</div>')
    A('<h3>2.3 浮层里回看前几问</h3>')
    A('<p>浮层最上面那块「#1 · 上一问」是<b>可滚动的历史</b>：滚轮往上翻就能看到前几问和它们的回答，右侧有细滚动条。默认停在最新一条；你往上翻的时候，新答案不会把视野拽回去，滚回底部自动继续跟随。右键「隐藏历史」可以收起，保留轮数由 <code>overlay.history_rounds</code>（默认 8）控制。</p>')
    A('<h3>2.4 输出设备</h3>')
    A('<p>保持「自动选择设备」即可。启动时它会挨个监听已插上的输出设备，'
      '谁在出声就用谁 —— 因为 Win11 允许把会议软件单独指定到某个耳机，只看系统默认设备会一句都听不到。</p>')
    A('<h3>2.5 断句：一句话不会被切成两三段</h3>')
    A('<p>面试官说话带呼吸停顿，早年版本一停顿就当「话说完了」，一句长问题会被答两三次。'
      '现在两层兜住：<b>停顿 800ms 才算说完</b>（<code>audio.silence_ms</code>），'
      '真被切开了，<b>0.9 秒内会把下半句拼回来</b>再作答（<code>audio.merge_s</code>），'
      '日志里能看到 <code>[asr] 拼接成一句（2 段）：…</code>。</p>')
    A('<div class="tip"><b>代价</b>停顿判断只多等 250ms，一次作答的总延迟仍在 2 秒上下；'
      '对方停下来让你答，就立刻答，不会多等。</div>')
    A('<h3>2.5 我的资料（决定答案像不像你）</h3>')
    A('</div>')

    A('<div class="chapter"><h2>2.6 我的资料（接着上一页）</h2>')
    A(fig("tut_02_profile.png", "「我的资料」页：简历 / JD / 回答风格 / 面经"))
    A('<p>三种东西，放进去就自动生效，不用改配置：</p>')
    A('<table><tr><th>放什么</th><th>怎么放</th><th>作用</th></tr>'
      '<tr><td>简历</td><td>点「导入简历文件」，支持 PDF / DOCX / TXT / MD</td>'
      '<td>进系统提示词，答案会贴着你真实的项目说，不会全是网上模板</td></tr>'
      '<tr><td>岗位 JD</td><td>粘贴到文本框</td><td>答案往岗位要求上靠</td></tr>'
      '<tr><td>面经 / 参考答案</td><td>点「导入面经文件」，可放多份</td>'
      '<td>按每道题<b>只检索最相关的 3 条</b>注入，不会把整本八股塞进去拖慢首字</td></tr></table>')
    A('<div class="tip"><b>面经怎么写最有效</b>'
      '每条形如「问题1：xxx」换行「答1：xxx」，或者「Q52 xxx」这种写法也认。'
      '文档里的标题行会被当成问题，检索命中率最高。</div>')
    A('<p>改完点右上角「保存并重载」。导入面经是当场生效的，不会动你还没保存的简历输入框。</p>')
    A('</div>')

    # ---------------- 3 开播
    A('<div class="chapter" id="c3"><h2><span class="no">3</span>开播：六行检查全绿再按开始</h2>')
    A(fig("tut_01_start.png", "「开始面试」页：开播检查 6 行 + 一条主按钮"))
    A('<p>六个绿点分别是：输出设备、识别模型、大模型密钥、简历/面经、手机答案页、读屏解题。'
      '<b>哪行不绿就点哪行</b>，会自动跳到设置页对应位置。</p>')
    A('<p>绿了以后按蓝色大按钮「开始面试」。这时会发生四件事：</p>')
    A('<ol><li>浮层出现在屏幕右上角（默认位置，可拖动）。</li>'
      '<li>开始监听输出设备，对方一说话就开始断句识别。</li>'
      '<li>手机答案页启动，日志里打出一行 <code>[lan] 答案页已开：http://…</code>。</li>'
      '<li>剪贴板监听打开。</li></ol>')
    A('<div class="warn"><b>共享屏幕怎么选</b>'
      '选「共享整个桌面 / 屏幕」：浮层在对方画面里是黑的（系统级采集排除，不是遮罩）。'
      '选「共享单个窗口」更保险，因为浮层本来就不在那个窗口里。</div>')
    A('</div>')

    # ---------------- 4 浮层
    A('<div class="chapter" id="c4"><h2><span class="no">4</span>浮层怎么看</h2>')
    A(fig("tut_06_overlay.png", "浮层：状态条 / 对方问题 / 答案正文 / 输入行 / 工具栏", "100%"))
    A('<table><tr><th>位置</th><th>是什么</th><th>怎么用</th></tr>'
      '<tr><td>最上细条</td><td>状态 + 电平条</td><td>绿→黄→红是对方音量，红说明够响，全灰说明没听到声音</td></tr>'
      '<tr><td>「对方」那行</td><td>识别出来的问题</td><td>看它有没有听错，鼠标停上去能看全文</td></tr>'
      '<tr><td>正文区</td><td>答案，逐字出现</td><td>内容长了会自动出细滚动条，滚上去看不会被拉回底部</td></tr>'
      '<tr><td>输入行</td><td>手动提问</td><td>网址被念错、或者你想问别的，直接打字；<b>留空按发送 = 重答最新一题</b></td></tr>'
      '<tr><td>工具栏</td><td>6 个按钮 + 设备下拉</td><td>见下表</td></tr></table>')
    A('<table><tr><th>按钮</th><th>作用</th></tr>'
      '<tr><td>自动回答 开/关</td><td>关掉后只识别不答题，省 token，也避免答半句被打断</td></tr>'
      '<tr><td>复制</td><td>答案进剪贴板（不会反过来被自己的剪贴板监听当题目）</td></tr>'
      '<tr><td>读屏</td><td>截当前屏幕做题，见第 6 章</td></tr>'
      '<tr><td>扫码</td><td>手机看答案，见第 5 章</td></tr>'
      '<tr><td>导出</td><td>把本场问答导成 txt</td></tr>'
      '<tr><td>资料</td><td>打开 profile 目录，拖文件进去即生效</td></tr></table>')
    A('<p>左键拖任意位置可以移动浮层；右键有菜单（重答、穿透、全部清空等）。</p>')
    A('</div>')

    # ---------------- 5 双机位
    A('<div class="chapter" id="c5"><h2><span class="no">5</span>双机位：手机扫码看答案</h2>')
    A('<p>有些面试要求双机位（手机拍你 + 电脑录屏）。这时候屏幕上不能有任何东西，'
      '就用这个模式：<b>答案只在你手上那台手机</b>。</p>')
    A(fig("tut_07_qr.png", "点「扫码」弹出的二维码：手机连同一 Wi-Fi 扫它", "58%"))
    A('<p>手机扫完就能看到和电脑一模一样的答案，跟着实时刷新：</p>')
    A(fig("phone_page.png", "手机端：问题一行灰字、答案逐字追加、底部能反向打字提问", "46%"))
    A('<p>三个细节：</p>')
    A('<ul><li>地址是 <code>http://电脑IP:端口/6位连接码/</code>，<b>连接码不对一律拒绝</b>，同一个 Wi-Fi 的同事也看不到。</li>'
      '<li>手机底部能打字提问，直接进同一条作答链路 —— 对方把题打在聊天框里时特别好用。</li>'
      '<li>二维码弹窗自己也做了采集排除，共享屏幕时对方看不到你扫了什么。</li></ul>')
    A('<div class="tip"><b>正确姿势</b>'
      '扫码成功后按 <span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">H</span> '
      '把浮层藏掉，屏幕上一个字都没有，答案在手机上。</div>')
    A('<div class="warn"><b>手机打不开先查这三样</b>'
      '① 两台设备是否同一个 Wi-Fi（校园网、酒店网络常做客户端隔离）；'
      '② 首次启动时 Windows 弹的「允许 Python 访问网络」有没有点「专用网络」；'
      '③ 手机上直接用浏览器敲屏幕上那行地址，能开就是二维码问题，不能开就是网络问题。</div>')
    A('</div>')

    # ---------------- 6 读屏
    A('<div class="chapter" id="c6"><h2><span class="no">6</span>读屏解题：笔试和截图题</h2>')
    A('<p>声音那条链路只听得到对方说话，题目要是显示在屏幕上（笔试、题库、PDF），按 '
      '<span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">S</span> '
      '或点浮层「读屏」：</p>')
    A('<ol><li>截当前整个屏幕（会存一份到 <code>records/shots/</code>，事后能核对当时看到什么）。</li>'
      '<li>缩到长边 1280、压成 JPEG，约 114KB，220 毫秒。</li>'
      '<li>视觉模型流式作答：选择题直接给选项字母，编程题给可运行代码，问答题给要点。</li></ol>')
    A('<table><tr><th>题型</th><th>实测首字</th><th>实测整段</th><th>输出</th></tr>'
      '<tr><td>单选 / 判断题</td><td>2.1s</td><td>3.2s</td><td>选项 + 一句理由</td></tr>'
      '<tr><td>手撕代码</td><td>3.2s</td><td>3.4s</td><td>282 字可运行代码 + 易错点</td></tr></table>')
    A('<div class="tip"><b>为什么要用 deepseek-flash</b>'
      '它支持图片输入。语音那条链路用的 deepseek-chat 是纯文本，发图会直接报错，两者互不影响。</div>')
    A('<div class="warn"><b>答成空白怎么办</b>'
      '视觉模型的「思考」也算 token。默认已经是「快（minimal）」+ 2200 上限；'
      '如果日志里出现 <code>finish=length</code>，把设置页「思考强度」保持「快」、'
      '或把 <code>config.yaml</code> 的 <code>vision.max_tokens</code> 调到 2600。'
      '字号太小的题先放大页面再读屏。</div>')
    A('</div>')

    # ---------------- 7 剪贴板
    A('<div class="chapter" id="c7"><h2><span class="no">7</span>剪贴板：题目是打字发来的</h2>')
    A('<p>面试官把题目打在聊天框里时，声音链路完全听不到。这个功能不用按任何键：</p>')
    A('<ul><li>复制那段文字（<span class="kbd">Ctrl</span>+<span class="kbd">C</span>），浮层直接开始作答，状态栏闪一行 <code>📋 剪贴板：…</code>。</li>'
      '<li>只接 8~800 字、看起来像问题的文本；纯网址、纯数字、太短的都忽略。</li>'
      '<li>同一条内容 6 秒内只触发一次，连点复制不会重复答。</li>'
      '<li><b>不会把你自己的答案当题目</b>：点浮层「复制」按钮时会把这段答案登记进忽略表。</li>'
      '<li>打开程序时会先「吃掉」当时剪贴板里的内容，所以开场前复制的旧东西不会凭空答一题。</li></ul>')
    A('<div class="warn"><b>如果一直不触发</b>'
      '① 是不是还没点「开始面试」（默认只在面试中监听）；'
      '② 文字是不是短于 8 个字；③ 是不是 6 秒内重复复制了同一段。</div>')
    A('</div>')

    # ---------------- 8 托盘
    A('<div class="chapter" id="c8"><h2><span class="no">8</span>托盘伪装与隐藏</h2>')
    A('<p>真实面试里最容易露馅的不是浮层，是托盘里那个陌生图标。右键托盘图标即可处理：</p>')
    A('<table><tr><th>菜单项</th><th>作用</th></tr>'
      '<tr><td>隐藏浮层（不留痕）</td><td>浮层直接消失，不弹任何提示；<span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">H</span> 叫回来</td></tr>'
      '<tr><td>托盘图标 ▸</td><td>七套任选：本程序图标 / 音乐 / 音量 / 无线网 / 安全 / 用户 / 几乎透明</td></tr>'
      '<tr><td>手机看答案（扫码）</td><td>同上，弹二维码</td></tr>'
      '<tr><td>读屏解题</td><td>同上</td></tr></table>')
    A('<p>换图标会记进 <code>settings.json</code>，下次启动还是它。'
      '托盘鼠标提示和浮层标题用的是中性的 <code>System Monitor</code>。'
      '浮层本身不占任务栏、不进 Alt-Tab，任务栏缩略图里也不会出现。</p>')
    A('<div class="tip"><b>最稳的组合</b>'
      '托盘图标切「音量」或「无线网」+ 浮层藏起来 + 手机看答案。这样对方就算让你"共享一下整个桌面"也看不到任何东西。</div>')
    A('</div>')

    # ---------------- 9 热键
    A('<div class="chapter" id="c9"><h2><span class="no">9</span>热键全表</h2>')
    A('<p>全部可以在 <code>config.yaml</code> 里改（<code>hotkeys</code> 段）。改完重启生效。</p>')
    A('<table class="hk-t"><tr><th style="width:168px">热键</th><th>作用</th><th>什么时候用</th></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">H</span></td><td>显示 / 隐藏浮层</td><td>对方突然要看屏幕</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">A</span></td><td>回答最新一条</td><td>「自动回答」关着时手动触发</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">V</span></td><td>复制当前答案</td><td>要贴到聊天框里</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">1</span>~<span class="kbd">4</span></td><td>重答最近第 N 条</td><td>识别错了，不想手打</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">S</span></td><td>读屏解题</td><td>笔试 / 截图题</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">Q</span></td><td>手机答案页二维码</td><td>双机位</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">C</span></td><td>清屏</td><td>擦掉痕迹，上下文还在</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">R</span></td><td>清屏 + 忘掉上文</td><td><b>换下一场面试前按一下</b></td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">T</span></td><td>鼠标穿透</td><td>浮层挡着点别的东西</td></tr>'
      '<tr><td class="hk"><span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">X</span></td><td>隐藏并退出</td><td>面试结束</td></tr></table>')
    A('<div class="warn"><b>一定要记住的一个键</b>'
      '<span class="kbd">Ctrl</span>+<span class="kbd">Alt</span>+<span class="kbd">R</span>。'
      '两场面试连着面时如果不按，上一场的话题会被当成"上文"，导致答错方向。</div>')
    A('</div>')

    # ---------------- 10 记录
    A('<div class="chapter" id="c10"><h2><span class="no">10</span>记录与复盘</h2>')
    A(fig("tut_03_records.png", "「面试记录」页：每场面试的问答存档，可导出 txt"))
    A('<p>每答完一题就落盘到 <code>records/&lt;时间&gt;.json</code>，同时「导出」按钮能导成 txt。'
      '面完不用回忆，直接看哪题答崩了、哪题首字慢。</p>')
    A('<p><b>建议每次面试结束做一遍</b>：把答得不好的题挑出来，换成自己的话写进面经文件，'
      '下一场同样的问题就会答得更顺。这套工具的"越用越准"就是这么来的。</p>')
    A('</div>')

    # ---------------- 11 排查
    A('<div class="chapter" id="c11"><h2><span class="no">11</span>出问题怎么办</h2>')
    A('<p>先双击目录里的 <code>diagnose.bat</code>，它会把环境、设备、采集排除结果打一份出来。</p>')
    A('<table><tr><th style="width:33%">现象</th><th>原因与处理</th></tr>'
      '<tr><td>装依赖卡住不动</td><td>默认源慢。关掉重跑 <code>install.bat</code>；日志在 <code>build\\pip.log</code></td></tr>'
      '<tr><td>模型下载一直 0%</td><td>镜像没生效或网络被限：换手机热点重试，已下载的分片会续传</td></tr>'
      '<tr><td>提示 cublas64_12.dll 找不到</td><td>有 N 卡但没装 CUDA，正常现象，自动退 CPU，不影响使用</td></tr>'
      '<tr><td>一句都识别不到</td><td>先放首歌看「输出设备」这行有没有电平；会议软件可能走的是另一个设备，等它自动探测完</td></tr>'
      '<tr><td>云端没比本地更准</td><td>先在设置里点「测一下」：报 401 是 Key 不对，'
      '报 ConnectTimeout 是网络/地址不对（国内直连 api.openai.com 常超时，用中转地址）；'
      '测通了却没变准，多半是采集设备选错了</td></tr>'
      '<tr><td>识别得对但答案文不对题</td><td>资料里没放简历/岗位，或面经命中了不相关条目：把 <code>notes.top_n</code> 调到 2</td></tr>'
      '<tr><td>共享屏幕里还能看到浮层</td><td>你的显卡/系统不支持采集排除：跑 <code>python tools\\diag_capture.py</code> 看回读；不支持就用双机位模式</td></tr>'
      '<tr><td>手机扫码打不开</td><td>不同 Wi-Fi / 防火墙没允许「专用网络」/ 校园网隔离</td></tr>'
      '<tr><td>读屏答空白</td><td>思考吃光额度：日志看 <code>finish=length</code>，保持「快」并把 <code>vision.max_tokens</code> 调大</td></tr>'
      '<tr><td>双开打不开</td><td>已经在运行了（托盘里找一下）；程序会自动清理上次的残留锁</td></tr>'
      '<tr><td>杀软报毒 / 删文件</td><td>无数字签名的绿色程序常见误报：把整个目录加白名单，或临时退出杀软再装</td></tr>'
      '</table>')
    A('<div class="warn"><b>贴日志最快的办法</b>'
      '<code>logs\\app.log</code> 里最后 30 行足够定位 90% 的问题，直接发给售后就行。'
      '日志里不会有你的 Key（只有「已配置 / 未配置」）。</div>')
    A('</div>')

    A('<div class="foot">'
      '这份教程随工具一起更新。截图里的名字、简历、面经全是示例数据，不代表你的内容会被上传——'
      '工具全程在本机跑：声音不出本机，答案走你自己的 Key，没有任何服务器。'
      '</div>')

    A('</div></body></html>')
    return "".join(parts)


def find_browser() -> str | None:
    for p in BROWSERS:
        if Path(p).exists():
            return p
    for name in ("chrome", "msedge"):
        w = shutil.which(name)
        if w:
            return w
    return None


def main() -> int:
    DOCS.mkdir(exist_ok=True)
    html = build_html()
    hp = DOCS / "使用教程.html"
    hp.write_text(html, encoding="utf-8")
    print(f"[doc] {hp}  {hp.stat().st_size // 1024} KB")

    exe = find_browser()
    if not exe:
        print("[doc] 没找到 Chrome/Edge，跳过 PDF（HTML 已可直接打开/打印）")
        return 0
    pp = DOCS / "使用教程.pdf"
    if pp.exists():
        pp.unlink()
    cmd = [exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
           f"--print-to-pdf={pp}", hp.as_uri()]
    r = subprocess.run(cmd, capture_output=True, timeout=180)
    if not pp.exists():
        print("[doc] PDF 生成失败:", r.stderr.decode("utf-8", "replace")[-400:])
        return 1
    print(f"[doc] {pp}  {pp.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())