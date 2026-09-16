"""TTS providers. synth() returns (actual_audio_path, word_timings|None) —
engines choose their own container; None timings means the caller estimates."""

from __future__ import annotations

import asyncio
import subprocess
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

from . import ProviderError
from ..project import WordTiming


class TTSProvider(ABC):
    @abstractmethod
    def synth(self, text: str, out_path: Path) -> tuple[Path, list[WordTiming] | None]:
        """Render narration near out_path (extension may change)."""


class EdgeTTSProvider(TTSProvider):
    """Microsoft Edge neural voices — free, no key, and word boundaries give
    exact caption timing. Requires network."""

    def __init__(self, voice: str = "en-US-AndrewNeural", rate: str = "+0%"):
        self.voice = voice
        self.rate = rate

    def synth(self, text, out_path):
        try:
            import edge_tts
        except ImportError as e:
            raise ProviderError("edge-tts not installed — pip install edge-tts") from e

        async def _run():
            words: list[WordTiming] = []
            try:
                comm = edge_tts.Communicate(text, self.voice, rate=self.rate,
                                            boundary="WordBoundary")
            except TypeError:  # edge-tts < 7 has no boundary kwarg; word events are its default
                comm = edge_tts.Communicate(text, self.voice, rate=self.rate)
            with open(out_path, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        start = chunk["offset"] / 1e7  # 100ns ticks -> s
                        words.append(WordTiming(
                            chunk["text"], round(start, 3),
                            round(start + chunk["duration"] / 1e7, 3)))
            return words

        words = asyncio.run(_run())
        if not out_path.exists() or out_path.stat().st_size == 0:
            raise ProviderError("edge-tts produced no audio")
        return out_path, (words or None)


class SAPIProvider(TTSProvider):
    """Windows built-in speech (System.Speech). Offline and dependency-free;
    robotic, and reports no word timings (caller estimates)."""

    def __init__(self, rate: int = 0):
        self.rate = max(-10, min(10, int(rate)))

    def synth(self, text, out_path):
        out_wav = out_path.with_suffix(".wav")
        # text goes through a temp file so the PS command stays ASCII-only
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False,
                                         encoding="utf-8-sig") as tf:
            tf.write(text)
            txt_path = tf.name
        wav_q = str(out_wav).replace("'", "''")
        txt_q = txt_path.replace("'", "''")
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {self.rate}; "
            f"$s.SetOutputToWaveFile('{wav_q}'); "
            f"$t = [IO.File]::ReadAllText('{txt_q}'); "
            "$s.Speak($t); $s.Dispose()"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=600)
        Path(txt_path).unlink(missing_ok=True)
        if proc.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size == 0:
            raise ProviderError(f"SAPI synthesis failed: {proc.stderr[-300:]}")
        return out_wav, None
