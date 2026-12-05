"""给图文教程截图：主界面五页 + 浮层 + 扫码弹窗。

内容全是编的（一份假简历、假面经、假问答），不会把你自己的资料拍进教程里。
必须用真实平台渲染（offscreen 下中文是方块），窗口会闪一下，grab 完就关。

跑法：python -m tools.shot_tutorial
产物：build/tut_*.png
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

from src import config as C  # noqa: E402
from src.app import lan_dialog  # noqa: E402
from src.lan import AnswerServer  # noqa: E402
from src.overlay import Overlay  # noqa: E402
from src.ui.window import MainWindow  # noqa: E402

OUT = C.ROOT / "build"
OUT.mkdir(exist_ok=True)

RESUME = """张伟 / 3 年 AI 应用开发 / 求职方向：大模型应用工程师

项目一 · 企业知识库问答（2024.03–2024.11）
- 负责检索链路：文档解析、语义分块、混合召回（BM25 + 向量）、cross-encoder 重排
- 用 context recall 与忠实度做离线评估，把「答非所问」从 23% 压到 6%
- 推理服务用 FastAPI + Docker 上线，P99 延迟 380ms

项目二 · 客服工单分类（2023.06–2024.02）
- BERT 微调 + 主动学习采样，标注量减少 60%，F1 0.91
- 用 ONNX Runtime 量化，单机 QPS 从 40 提到 130

技能：Python / PyTorch / Transformers / RAG / vLLM / Java Spring Boot / Docker"""

JD = """岗位：大模型应用工程师（AI Agent 方向）
- 负责 RAG / Agent 链路的工程化落地，指标与成本双负责
- 熟悉 Python，了解向量数据库与检索优化
- 有线上服务经验，能定位延迟与稳定性问题"""

STYLE = """口语作答，先给结论再给依据，180 字以内说完，不分点、不复述问题。"""

NOTES = [
    "Python基础与高阶语法面经.docx（86 条）",
    "机器学习面经.docx（72 条）",
    "深度学习与Transformer面经.docx（42 条）",
]

RECORDS = [
    ("12:25:10", "先做个自我介绍吧，重点讲一下你在 AI 这块做过什么"),
    ("12:25:31", "Transformer 里的自注意力机制是怎么计算的？为什么除以根号 d？"),
    ("12:25:52", "你在项目里怎么解决大模型回答不稳、前后矛盾的问题"),
    ("12:26:13", "微调和提示词工程各适合什么场景，你会怎么选"),
]

LOGS = [
    "[config] LLM=https://api.deepseek.com/v1 · 模型=deepseek-chat · ASR=small · 设备=自动",
    "[profile] 简历 620 字 · JD 118 字 · 面经 200 条",
    "[hotkey] 已注册 13 组：显隐=ctrl+alt+h · 读屏=ctrl+alt+s · 扫码=ctrl+alt+q …",
    "[clip] 监听已开（8~800 字，间隔 700ms）",
    "[lan] 答案页已开：http://192.168.1.7:8060/K7M2QP/（连接码 K7M2QP）",
    "[status] 面试开始 · 简历620字 · 面经200条",
    "[asr] 1.94s «先做个自我介绍吧，重点讲一下你在AI这块做过什么»",
    "[ctx] 携带上文 0 轮",
    "[llm] 1.56s 首字0.72s",
    "[clip] 捕获 34 字：请解释一下 transformer 的位置编码…",
    "[vision] 3.38s · 首字 3.16s · 282 字 · effort=minimal",
]

Q = "面试官：你简历里写了做过 RAG，为什么检索要用 IDF 加权的关键词，而不是直接上向量检索？"
A = (
    "因为面试场景对延迟最敏感，向量检索要先跑 embedding 再算相似度，一次至少几百毫秒，"
    "还得为 300MB 依赖腾地方；我这套是纯 Python 分词加 IDF 打分，200 条面经里挑 3 条只要几毫秒，"
    "而且冻在本地、断网也能用。真要说不足，是同义词召回不如向量，词面不重合就会漏，"
    "所以我把每条面经的问题行也一起索引了，靠它把语义兜回来。"
)


def grab(w: QWidget, name: str, times: int = 4) -> Path:
    w.show()
    for _ in range(times):
        QApplication.processEvents()
    p = OUT / name
    w.grab().save(str(p))
    w.hide()
    return p


def _fake_env(name: str) -> str:
    """教程里不能出现真 Key 的前缀，统一换成假的。"""
    return "sk-demo1234567890abcdef" if name else ""


def shot_main(cfg: dict) -> list[Path]:
    C.env = _fake_env  # 只在截图期间生效，进程退出即还原
    w = MainWindow(cfg)
    w.resize(1180, 780)
    w.load_settings_view(cfg, ["扬声器 (Senary Audio)", "扬声器 (MCHOSE V9 PRO HEADSET)"], True)
    w.load_profile_view(RESUME, JD, STYLE, NOTES)
    w.set_notes(NOTES)
    w.load_records(RECORDS)
    for line in LOGS:
        w.append_log(line)
    w.set_readiness(
        {
            "device": ("自动选择（按音量挑）", True, ""),
            "asr": ("small · 本地", True, ""),
            "key": ("已配置", True, ""),
            "profile": ("简历 620 字 · 面经 200 条", True, ""),
            "lan": ("192.168.1.7:8060 · 码 K7M2QP", True, ""),
            "vision": ("可用 · deepseek-flash · 截图上限 1280px", True, ""),
        }
    )
    out = []
    for idx, name in ((0, "tut_01_start.png"), (1, "tut_02_profile.png"),
                      (2, "tut_03_records.png"), (3, "tut_04_settings.png"),
                      (4, "tut_05_log.png")):
        w.goto(idx)
        out.append(grab(w, name))
    return out


def shot_overlay(cfg: dict) -> Path:
    o = Overlay(cfg)
    o.sig_question.emit(Q)
    for piece in A:
        o.sig_delta.emit(piece)
    o.sig_status.emit("就绪 · 扬声器 (Senary Audio) · 上文 3 轮 · 首字 0.6s")
    o.resize(620, 520)
    return grab(o, "tut_06_overlay.png", times=6)


def shot_lan(cfg: dict) -> Path:
    srv = AnswerServer(cfg)
    url = srv.start()
    host = QWidget()
    host.resize(1, 1)
    shown = url.replace(srv.ip, "192.168.1.7").replace(srv.token, "K7M2QP")
    dlg = lan_dialog(host, shown, "K7M2QP", on_copy=lambda m: None)
    p = grab(dlg, "tut_07_qr.png", times=6)
    dlg.close()
    srv.stop()
    return p


def main() -> int:
    app = QApplication(sys.argv)
    cfg = C.load_config()
    jobs = (shot_main, lambda c: [shot_overlay(c)], lambda c: [shot_lan(c)])
    for fn in jobs:
        try:
            for p in fn(cfg):
                print(f"[shot] {p.name}  {p.stat().st_size // 1024} KB", flush=True)
        except Exception as e:  # noqa: BLE001
            import traceback

            print(f"[shot] 失败: {type(e).__name__} {e}", flush=True)
            traceback.print_exc()
    app.exit(0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())