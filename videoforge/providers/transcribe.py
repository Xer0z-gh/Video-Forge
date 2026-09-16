"""Speech-to-text providers. transcribe() returns word dicts in the exact
shape the kernel transcript surface reads from asset metadata:
[{"word": str, "start": seconds, "end": seconds}, ...]."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from . import ProviderError


class Transcriber(ABC):
    @abstractmethod
    def transcribe(self, path: Path) -> list[dict]:
        """Word-level transcription of a media file."""


class FasterWhisperTranscriber(Transcriber):
    """Local Whisper via faster-whisper (CTranslate2) — free and offline
    after the first model download; word timestamps drive the transcript
    editor.

    Whisper is trained toward clean text and tends to drop disfluencies,
    which would leave filler-word removal nothing to find — the initial
    prompt biases it to keep them.
    """

    FILLER_PROMPT = ("Umm, uh, er, hmm... okay. Transcribe exactly, keeping "
                     "filler words like um, uh, er, hmm.")

    def __init__(self, model_size: str = "base", device: str = "cpu",
                 compute_type: str = "int8", language: str | None = None,
                 keep_fillers: bool = True):
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise ProviderError(
                "faster-whisper not installed — pip install faster-whisper "
                '(or ingest with --no-stt)') from e
        self.model = WhisperModel(model_size, device=device,
                                  compute_type=compute_type)
        self.language = language
        self.keep_fillers = keep_fillers

    def transcribe(self, path):
        segments, _info = self.model.transcribe(
            str(path),
            word_timestamps=True,
            language=self.language,
            vad_filter=True,
            initial_prompt=self.FILLER_PROMPT if self.keep_fillers else None,
        )
        words: list[dict] = []
        for seg in segments:
            for w in seg.words or []:
                text = w.word.strip()
                if text:
                    words.append({"word": text, "start": round(w.start, 3),
                                  "end": round(w.end, 3)})
        return words


class FixtureTranscriber(Transcriber):
    """Canned words for tests and offline dry-runs."""

    def __init__(self, words: list[dict]):
        self.words = list(words)

    def transcribe(self, path):
        return list(self.words)
