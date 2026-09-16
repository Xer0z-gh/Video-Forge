import pytest

from videoforge.providers import ProviderError, with_retry
from videoforge.providers.llm import FixtureProvider, complete_json, extract_json


def test_extract_plain():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_extract_fenced():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```\nDone.') == {"a": 1}


def test_extract_bare_fence():
    assert extract_json('```\n{"a": 1}\n```') == {"a": 1}


def test_extract_prose_wrapped():
    assert extract_json('Here you go: {"a": {"b": 2}} hope that helps') == {"a": {"b": 2}}


def test_extract_no_json_raises():
    with pytest.raises(ValueError):
        extract_json("no json here at all")


def test_fixture_sequence_and_call_capture():
    f = FixtureProvider(['{"x": 1}', '{"x": 2}'])
    assert f.complete("p1") == '{"x": 1}'
    assert f.complete("p2") == '{"x": 2}'
    assert f.calls == ["p1", "p2"]


def test_complete_json_repairs_bad_reply():
    f = FixtureProvider(["this is not json", '{"ok": true}'])
    assert complete_json(f, "prompt") == {"ok": True}
    assert "not valid JSON" in f.calls[1]


def test_complete_json_gives_up_after_repair():
    f = FixtureProvider(["nope", "still nope"])
    with pytest.raises(ProviderError):
        complete_json(f, "prompt")


def test_with_retry_retries_then_succeeds():
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("transient")
        return "ok"

    assert with_retry(flaky, attempts=3, base_delay=0.0) == "ok"
    assert len(attempts) == 3


def test_with_retry_raises_provider_error():
    def always_fails():
        raise RuntimeError("boom")

    with pytest.raises(ProviderError):
        with_retry(always_fails, attempts=2, base_delay=0.0)
