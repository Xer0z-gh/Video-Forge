"""LLM providers. Stages never import a concrete provider — they receive one
via the pipeline context, selected in videoforge.json."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from abc import ABC, abstractmethod

from . import ProviderError, with_retry


class LLMProvider(ABC):
    @abstractmethod
    def complete(self, prompt: str, system: str | None = None,
                 max_tokens: int = 16000) -> str:
        """Return the model's text completion for prompt."""


class ClaudeCLIProvider(LLMProvider):
    """Runs prompts through the locally installed `claude` CLI.

    Uses the machine's existing Claude Code login — no API key, no extra
    billing setup. model=None uses the CLI's configured default model.
    """

    def __init__(self, model: str | None = None, timeout: int = 600):
        self.model = model
        self.timeout = timeout
        self.exe = shutil.which("claude")
        if not self.exe:
            raise ProviderError(
                "`claude` CLI not found on PATH — install Claude Code or "
                "switch llm_provider to 'anthropic' in videoforge.json")

    def complete(self, prompt, system=None, max_tokens=16000):
        full = f"{system}\n\n{prompt}" if system else prompt
        cmd = [self.exe, "-p", "--output-format", "text"]
        if self.model:
            cmd += ["--model", self.model]
        proc = subprocess.run(cmd, input=full, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=self.timeout)
        if proc.returncode != 0:
            raise ProviderError(
                f"claude CLI exited {proc.returncode}: {proc.stderr[-500:]}")
        out = proc.stdout.strip()
        if not out:
            raise ProviderError("claude CLI returned empty output")
        return out


class AnthropicAPIProvider(LLMProvider):
    """Direct Anthropic API via the official SDK (pip install anthropic).

    Credentials resolve from the environment (ANTHROPIC_API_KEY or an
    `ant auth login` profile).
    """

    DEFAULT_MODEL = "claude-opus-4-8"

    def __init__(self, model: str | None = None):
        try:
            import anthropic
        except ImportError as e:
            raise ProviderError(
                "`anthropic` package not installed — pip install anthropic, "
                "or use llm_provider 'claude-cli'") from e
        self.client = anthropic.Anthropic()
        self.model = model or self.DEFAULT_MODEL

    def complete(self, prompt, system=None, max_tokens=16000):
        kwargs: dict = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system
        resp = self.client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise ProviderError("model refused the request")
        text = "".join(b.text for b in resp.content if b.type == "text")
        if not text.strip():
            raise ProviderError(f"empty completion (stop_reason={resp.stop_reason})")
        return text


class FixtureProvider(LLMProvider):
    """Canned responses, consumed in order. For tests and offline dry-runs."""

    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.calls: list[str] = []

    def complete(self, prompt, system=None, max_tokens=16000):
        self.calls.append(prompt)
        if not self.responses:
            raise ProviderError("fixture exhausted")
        return self.responses.pop(0)


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a completion that may wrap it in
    markdown fences or prose."""
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    candidate = m.group(1) if m else None
    if candidate is None:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError(f"no JSON object found in completion: {text[:200]!r}")
        candidate = text[start:end + 1]
    return json.loads(candidate)


def complete_json(llm: LLMProvider, prompt: str, system: str | None = None,
                  max_tokens: int = 16000, repair_attempts: int = 1) -> dict:
    """Completion that must parse as JSON; one self-repair round-trip on a
    malformed reply."""
    attempt_prompt = prompt
    last_err: Exception | None = None
    for _ in range(repair_attempts + 1):
        raw = with_retry(
            lambda p=attempt_prompt: llm.complete(p, system=system, max_tokens=max_tokens),
            label="LLM completion")
        try:
            return extract_json(raw)
        except (ValueError, json.JSONDecodeError) as e:
            last_err = e
            attempt_prompt = (
                f"{prompt}\n\nYour previous reply was not valid JSON "
                f"({str(e)[:200]}). Respond with ONLY the JSON object.")
    raise ProviderError(f"could not get valid JSON from LLM: {last_err}")
