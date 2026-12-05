from __future__ import annotations

import os

from src import config as C


def test_deep_merge_preserves_inputs():
    base = {"a": {"x": 1, "y": 2}, "b": [1, 2]}
    over = {"a": {"y": 9, "z": 3}, "b": [3]}
    merged = C.deep_merge(base, over)
    assert merged == {"a": {"x": 1, "y": 9, "z": 3}, "b": [3]}
    assert base["a"]["y"] == 2  # 原对象不被修改


def test_typed_getters():
    cfg = {
        "n": "42",
        "bad_n": "abc",
        "f": "1.5",
        "b_true": "YES",
        "b_false": "off",
        "items": "RAG, 微调，LoRA 量化",
    }
    assert C.get_int(cfg, "n", 0) == 42
    assert C.get_int(cfg, "bad_n", 7) == 7
    assert C.get_float(cfg, "f", 0.0) == 1.5
    assert C.get_bool(cfg, "b_true", False) is True
    assert C.get_bool(cfg, "b_false", True) is False
    assert C.get_list(cfg, "items") == ["RAG", "微调", "LoRA", "量化"]


def test_mask_key():
    assert C.mask_key("") == ""
    assert C.mask_key("abcd") == "…"
    assert C.mask_key("sk-123456") == "sk…56"
    assert C.mask_key("sk-abcdef123456wxyz") == "sk-abc…wxyz"


def test_write_env_and_user_settings(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(C, "DOTENV", dotenv)
    monkeypatch.setattr(C, "USER_SETTINGS", settings)
    monkeypatch.setattr(C, "_dotenv_loaded", False)
    monkeypatch.delenv("TEST_IC_KEY", raising=False)

    C.write_env({"TEST_IC_KEY": "sk-test-9999"})
    assert os.environ.get("TEST_IC_KEY") == "sk-test-9999"
    assert "TEST_IC_KEY=sk-test-9999" in dotenv.read_text(encoding="utf-8")

    C.write_env({"TEST_IC_KEY": ""})  # 空串不改旧值
    assert os.environ.get("TEST_IC_KEY") == "sk-test-9999"

    C.write_env({"TEST_IC_KEY": None})  # None 删除
    assert "TEST_IC_KEY" not in os.environ

    C.save_user_settings({"llm.model": "gpt-test", "vision.keep_shots": 12})
    loaded = C.load_user_settings()
    assert loaded == {"llm": {"model": "gpt-test"}, "vision": {"keep_shots": 12}}
