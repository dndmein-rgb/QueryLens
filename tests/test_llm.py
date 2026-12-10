"""Offline tests for the LLM adapter and factory."""

import pytest

from querylens.llm import LLMError, _text_of, build_llm


def test_text_of_accepts_plain_string():
    assert _text_of('{"sql": "x"}') == '{"sql": "x"}'


def test_text_of_joins_text_parts_and_skips_others():
    content = [
        {"type": "text", "text": '{"sql": '},
        {"type": "image_url", "image_url": "ignored"},
        {"type": "text", "text": '"x"}'},
    ]
    assert _text_of(content) == '{"sql": "x"}'


def test_text_of_rejects_empty_content():
    with pytest.raises(LLMError):
        _text_of([{"type": "image_url", "image_url": "only images"}])


def test_build_llm_names_the_missing_key(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        build_llm("groq", "llama-3.3-70b-versatile")
