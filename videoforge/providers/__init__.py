"""Provider plumbing shared by LLM and TTS backends."""

from __future__ import annotations

import time


class ProviderError(RuntimeError):
    pass


def with_retry(fn, attempts: int = 3, base_delay: float = 2.0, label: str = "provider call"):
    """Run fn(), retrying transient failures with exponential backoff."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # provider/network failures are opaque — retry all
            last = e
            if i < attempts - 1:
                time.sleep(base_delay * (2 ** i))
    raise ProviderError(f"{label} failed after {attempts} attempts: {last}") from last
