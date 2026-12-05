from __future__ import annotations

from src.profile import NotesIndex, parse_entries, tokenize


def test_tokenize_cjk_and_latin():
    toks = tokenize("讲一下 Transformer 的自注意力机制和 LoRA 微调")
    assert "transformer" in toks
    assert "lora" in toks
    assert "自注" in toks and "微调" in toks
    assert "的是" not in toks


def test_parse_entries_qa_and_markdown_headings():
    text = """# RAG 系统
## 召回与重排
先做向量检索再做 Cross-Encoder 重排。

问1：为什么需要重排？
答1：粗排速度快但精度有限，重排提升 Top-K 准确率。
"""
    entries = parse_entries(text)
    assert len(entries) == 2
    assert "RAG 系统 / 召回与重排" in entries[0].q
    assert "Cross-Encoder" in entries[0].a
    assert entries[1].q == "为什么需要重排？"
    assert "Top-K" in entries[1].a


def test_notes_search_budget_and_synonyms(tmp_path):
    note = tmp_path / "ml.md"
    note.write_text(
        "# 推理加速\n"
        "## 首字延迟优化\n"
        "开启前缀缓存（Prefix Cache）和投机采样，有效缩短首字延迟。\n\n"
        "## 显存管理\n"
        "使用 PagedAttention 避免连续显存分配造成的碎片和溢出。\n",
        encoding="utf-8",
    )
    idx = NotesIndex(tmp_path).load()
    assert idx.count == 2

    hit = idx.search("回答太卡顿了怎么优化", top_n=2, budget=120, qa_max=80, min_score=0.1)
    assert "首字延迟优化" in hit
    assert len(hit) <= 130  # 严格受 budget 约束

    hit_oom = idx.search("模型推理爆显存怎么办", top_n=2, budget=300, qa_max=200, min_score=0.1)
    assert "PagedAttention" in hit_oom
