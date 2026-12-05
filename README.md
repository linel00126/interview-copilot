# interview-copilot

Windows 上的**实时字幕 / 提词浮层**：抓取系统正在播放的声音（对方说话），本地或云端转成文字，再用大模型即时给出一段可直接照读的口语化回答，浮层贴在屏幕上，但不会被屏幕共享、录屏或截图拍到。

<p align="center">
  <img src="docs/screens/06-浮层.png" width="46%" alt="浮层">
  <img src="docs/screens/04-设置.png" width="46%" alt="设置">
</p>

## 它解决什么问题

在线会议 / 面试里最常见的情况：对方问了一长串，你在两秒内要给出结构清晰、有数据、有细节的回答——大脑空白，只能临场编。

这个工具把「听清问题 → 想答案 → 组织语言」这三步压到 1 秒内：屏幕上出现一段可以直接照读的口语答案，你照着说就行。它同时也是一个**无障碍工具**：听力不便的人可以拿它看实时字幕，不需要额外买硬件。

## 特性

- **系统声音回环采集**：走 WASAPI loopback，直接抓"正在播放"的声音，不用声卡回放、不用虚拟线缆、不占麦克风。
- **断句不切碎**：能量 VAD + 静音间隔判定（默认 1.2 秒才算说完，1.8 秒内的话拼回同一句），一句话不会切成三段答三遍。
- **识别可本地可云端**：本地 faster-whisper（离线、0 成本），或任意 OpenAI 兼容接口（OpenAI / 阿里百炼 qwen3-asr-flash / 硅基流动 / 自建 one-api）。云端挂了自动回落本地。
- **答案带你的资料**：导入简历、目标 JD、面经，检索出与当题最相关的片段塞进提示词，答案里会出现你自己的项目细节，而不是通用模板。
- **采集排除**：`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`，Windows 官方 API（和 Electron 的 `setContentProtection(true)` 同一套），共享屏幕 / 录屏 / 截图里浮层是空白的。
- **手机看答案**：内置局域网答案页 + 二维码，手机扫码就能看同一份答案，用来应付第二机位。
- **读屏解题 / 剪贴板监听**：截当前屏幕交给视觉模型（选择题给选项、编程题给可运行代码）；复制一段题目自动作答。
- **每场留档**：问答记录落 `records/*.json`，可导出 TXT 复盘。

## 快速开始

要求：**Windows 10/11 + Python 3.10~3.13**（3.12 / 3.13 最稳）。

```bat
git clone https://github.com/<you>/interview-copilot.git
cd interview-copilot
install.bat
```

`install.bat` 会装依赖、下载本地识别模型（约 464 MB，可用 `install.bat nomodel` 跳过）、生成图标和桌面快捷方式。嫌慢就加镜像：脚本里已经默认走阿里云 / 清华 PyPI 镜像和 HF 镜像。

手动装也一样：

```bat
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
python -m src.app
```

**填 Key**：打开程序 → 设置 → 大模型，把 API Key 粘进去 → 保存（写进本机 `.env`，明文，只在这台电脑）。识别则在同一页的「识别」卡片里填 Base URL / 模型 / Key，点「测一下」验证连通。

不想用任何云服务也行：`asr.provider: local`，全程离线，只花自己的电费。

## 截图

| 手机看答案 | 填 Key |
|---|---|
| <img src="docs/screens/07-手机看答案.png" width="320"> | <img src="docs/screens/09-填Key.png" width="420"> |

## 识别后端怎么选

| 方案 | 延迟 | 成本 | 准确率（中文口语） | 适合 |
|---|---|---|---|---|
| 本地 `faster-whisper-small` | 2.0~2.2s | 0 | 一般（8 题约 31 处错字） | 断网、零成本、隐私敏感 |
| OpenAI `gpt-4o-mini-transcribe` | 0.5~1.0s | 按量计费 | 好 | 有官方或中转 Key |
| 阿里百炼 `qwen3-asr-flash` | 0.4~0.7s | 约 0.8 元/小时 | 好（8 题 1 处错字） | 国内网络最省心 |

百炼走的是 `chat/completions` 的 `input_audio`（不是 `/audio/transcriptions`，后者在百炼上返回 404），程序会按模型名自动选通道，不用你配。

## 配置

`config.yaml` 是默认值，界面上改的写到 `settings.json` 覆盖它。常用项：

| 键 | 默认 | 说明 |
|---|---|---|
| `asr.provider` | `auto` | `auto` 有云 Key 走云端 / `local` 只用本地 / `cloud` 只用云端 |
| `asr.cloud.base_url` | `https://api.openai.com/v1` | 中转、自建 one-api 就改这里 |
| `asr.cloud.model` | `gpt-4o-mini-transcribe` | 或 `qwen3-asr-flash`、`whisper-1` |
| `audio.silence_ms` | `1200` | 静音多久算说完；调小更快、容易切碎 |
| `audio.merge_s` | `1.8` | 两段间隔小于它就拼回一句 |
| `llm.model` | `deepseek-chat` | 任意 OpenAI 兼容模型 |
| `llm.history_turns` | `10` | 记住多少轮上下文（代词、追问靠它） |
| `overlay.theme` | `dark` | `dark` / `light` / `clear`（全透明只留字） |
| `overlay.text_alpha` | `0.4` | 透明模式下的文字透明度 |

## 系统提示词（默认留空）

仓库里**不带**任何调好的提示词：`config.yaml` 的 `llm.system_prompt` 是空字符串，留空时用 `src/llm.py` 里一句中性兜底——

> 你是候选人的实时提词助手。根据对方的问题，用简体中文口语给出一段可以直接念出来的回答。问题来自语音识别，可能有错别字，先自行纠正再回答；不复述问题，不客套，直接给答案。

想让它答得更合你口味，就在 `config.yaml` 里自己写。最小可用模板：

```yaml
llm:
  system_prompt: |
    你是候选人的实时提词助手，候选人应聘的是 {岗位}。
    回答要求：100~200 字，口语，先说结论再补一句原因，不复述问题，不复述上文。
    遇到追问先结合上文补全问题再答；听不清就在开头写「(听不清，按 X 理解)」。
```

再配 `profile/style.txt`（语气）、`profile/resume.txt`（简历）、`profile/jd.txt`（岗位要求），答案里就会出现你自己的项目细节。这些文件都在 `.gitignore` 里，不会被提交。

## 热键

| 键 | 作用 |
|---|---|
| `Ctrl+Alt+H` | 显示 / 隐藏浮层 |
| `Ctrl+Alt+A` | 对最新一段重新作答 |
| `Ctrl+Alt+V` | 复制当前答案 |
| `Ctrl+Alt+1~4` | 重答第 1~4 轮 |
| `Ctrl+Alt+C` | 清屏 |
| `Ctrl+Alt+R` | 清空上文 |
| `Ctrl+Alt+T` | 鼠标穿透（浮层不挡点击） |
| `Ctrl+Alt+S` | 读屏解题 |
| `Ctrl+Alt+Q` | 手机看答案（二维码） |
| `Ctrl+Alt+X` | 退出 |

## 工作原理

```
系统播放的声音 ──WASAPI loopback──▶ 16 kHz 单声道
        │
        ├─ 能量 VAD 切段（100 ms 帧 / 静音 1.2 s / 预录 0.3 s）
        │
        ├─ 识别（本地 whisper 或云端）──▶ 文字（术语回写、繁转简）
        │
        ├─ 简历 / JD / 面经检索（IDF，预算 1200 字）──▶ 提示词
        │
        └─ 大模型流式作答（前缀缓存，首字 0.3~0.9 s）──▶ 浮层 / 手机页 / 记录
```

隐身那一步没有任何魔法：浮层窗口调用 `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)`，之后所有走 DWM 的采集（共享屏幕、OBS、QQ/微信截图）拿到的都是空白，而本机显示正常。

## 目录结构

```
src/
  app.py        桌面程序入口（托盘、热键、单实例、命令行）
  engine.py     会话：采集 + 识别 + 作答 + 记录
  audio.py      WASAPI 回环采集、VAD 断句、设备探测
  asr.py        本地 faster-whisper / 云端转写 / 兜底切换
  llm.py        大模型流式作答、前缀缓存、上下文
  pipeline.py   识别→合并→检索→作答的流水线
  profile.py    简历 / JD / 面经解析与检索
  overlay.py    浮层窗口 + 采集排除
  lan.py        局域网答案页（手机扫码）
  vision.py     读屏解题（截图 + 视觉模型）
  clipwatch.py  剪贴板监听
  ui/           主窗口（5 页无边框界面）
tools/          安装辅助、截图、教程生成、自测脚本
tests/          pytest：断句、配置、检索、UI 冒烟
docs/screens/   截图
```

## 常见问题

**开始面试后没反应？** 设置里看「输出设备」那行，手动选成你实际在用的扬声器 / 耳机；蓝牙耳机切过去要 1~2 秒。`python -m tools.diag_capture.py` 会打印每个设备有没有声音。

**有字幕但没答案？** 大模型 Key 没配或余额没了。日志页会直接写 `LLM 客户端初始化失败：…`。

**答案太短 / 太长？** 默认提示词没有字数约束——在 `config.yaml` 的 `llm.system_prompt` 里写一句「100~200 字」，或调 `llm.max_tokens`。

**识别不准？** 换云端（云端比本地 whisper 准一截）；把 `asr.local.hotwords` 加上你的专业词；术语（RAG / LLM / API Key）程序已经会做同音回写。

**手机打不开答案页？** 两台设备必须同一个 WiFi（手机热点也行），公司网络 / 校园网常做客户端隔离。地址和 6 位连接码在「设置 → 手机答案页」或扫码弹窗里。

**会不会被检测到？** 浮层用 Windows 官方采集排除 API，常见采集路径（共享屏幕、录屏、截图）都拿不到它；但它不是反作弊对抗工具——任务栏、Alt+Tab、进程列表照样能看到程序在跑。

## 已知限制

- 仅 Windows（依赖 WASAPI 与 `SetWindowDisplayAffinity`）。
- 只抓"正在播放"的混音，会议软件开了"独占模式"或系统音量为 0 时抓不到。
- 长会议连续跑几小时，内存会缓慢增长（记录缓存在内存里），建议每场重开。
- 本地模型首次加载要 5~25 秒（取决于有没有预热），云端则没有这个开销。

## 免责声明

本项目用于个人学习、会议实时字幕等用途。具体使用场景是否合规由使用者自行判断并承担，请遵守你所参加的面试 / 会议 / 通话所在方的规则与当地法律。

## License

MIT，见 [LICENSE](LICENSE)。