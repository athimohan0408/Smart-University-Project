"""Speech-to-text. Pluggable: ``stt.backend`` = faster_whisper (offline) | text (typed input).

Faster-Whisper runs offline on the kiosk CPU. Its ``initial_prompt`` is filled with faculty names
and programme codes from the KB, which makes Whisper spell "Dr Thirunavukkarasu V" or "MSAIM"
the way the KB does instead of guessing ("Tiruna Vukarasu", "M.S. aim"). rag-core's entity linker
already tolerates ASR splits and lower case, so the transcript is passed on as it is.
"""

from __future__ import annotations

import time
from typing import Protocol

import numpy as np
from pydantic import BaseModel

from voice_memory.config import STTSettings
from voice_memory.kb import KBView


class Transcript(BaseModel):
    text: str
    language: str | None = None
    confidence: float | None = None  # mean token probability where the backend gives one
    latency_ms: float


class SpeechToText(Protocol):
    def transcribe(self, audio: np.ndarray, sample_rate: int, language: str | None = None) -> Transcript:
        """``audio``: mono float32 in [-1, 1]. ``language``: what the visitor is known to be speaking (a language button,
        or the conversation so far); without it the language is worked out from the audio."""
        ...


def kb_prompt(kb: KBView, limit: int) -> str:
    """A Whisper initial prompt: the spellings visitors' words should map to."""
    names = sorted({p.name for p in kb.people.values()})[:limit]
    codes = sorted({n for cid, n in kb.names.items() if cid.startswith(("programme:", "course:")) and n.isupper()})
    return "CHRIST University receptionist, Central Block eighth floor. " + ", ".join([*names, *codes[:20]]) + "."


class FasterWhisperSTT:
    """Three models, because the large one is slow: a tiny one finds out which language is being spoken (about a second),
    a small one transcribes English, and the large one is loaded, on first use, only for the Indian languages, where the
    small one is not accurate enough. Loading it lazily also keeps its ~1 GB out of memory on a kiosk that only hears English."""

    def __init__(self, cfg: STTSettings, language: str, prompt: str | None = None):
        import os

        from faster_whisper import WhisperModel  # optional extra: pip install -e .[stt]

        self._cls = WhisperModel
        self._threads = cfg.cpu_threads or min(8, os.cpu_count() or 4)
        self._models: dict[str, object] = {}
        self._cfg = cfg
        self._english_only = cfg.model.endswith(".en")
        self._allowed = ["en"] if self._english_only else (cfg.languages or [language])
        self._fast = cfg.fast_model or cfg.model
        self._detect = cfg.detect_model or self._fast
        self._prompt = prompt
        self._get(self._detect)  # the quick ones are wanted at once; the large one waits until someone needs it
        self._get(self._fast)

    def _get(self, name: str):
        m = self._models.get(name)
        if m is None:
            m = self._models[name] = self._cls(name, device=self._cfg.device, compute_type=self._cfg.compute_type,
                                               cpu_threads=self._threads)
        return m

    def _language(self, audio: np.ndarray, hint: str | None = None) -> str:
        """Which of the allowed languages is being spoken: Whisper's own language scores, restricted to those (it
        would otherwise sometimes pick a neighbour such as Marathi for Hindi, or Urdu)."""
        if len(self._allowed) == 1:
            return self._allowed[0]
        # Always listen: a visitor may change language mid-conversation, with or without touching the language bar. What was
        # chosen (the button, or the conversation so far) decides only when the audio is not clearly another language.
        try:
            _, _, probs = self._get(self._detect).detect_language(audio, language_detection_segments=1)
            ranked = sorted(((p, code) for code, p in probs if code in self._allowed), reverse=True)
            if ranked:
                top_p, top = ranked[0]
                if hint in self._allowed and hint != "en" and top != hint and top_p < self._cfg.switch_confidence:
                    return hint  # not sure it is another language: keep the one chosen (Kannada is often heard as Tamil)
                return top
        except Exception:  # noqa: BLE001 - detection failed: let transcribe() decide
            pass
        return hint if hint in self._allowed else self._allowed[0]

    def transcribe(self, audio: np.ndarray, sample_rate: int, language: str | None = None) -> Transcript:
        if sample_rate != 16000:
            raise ValueError("faster-whisper expects 16 kHz audio (audio.sample_rate)")
        start = time.perf_counter()
        audio = audio.astype(np.float32)
        language = self._language(audio, language)
        model = self._get(self._fast if language == "en" else self._cfg.model)
        # the KB-names prompt is English text: it helps English, and only confuses speech in another language
        segments, info = model.transcribe(
            audio, language=language, beam_size=self._cfg.beam_size,
            initial_prompt=self._prompt if language == "en" else None, vad_filter=True, condition_on_previous_text=False,
        )
        segments = list(segments)
        text = " ".join(s.text.strip() for s in segments).strip()
        probs = [float(np.exp(s.avg_logprob)) for s in segments]
        return Transcript(
            text=text, language=info.language, confidence=round(sum(probs) / len(probs), 3) if probs else None,
            latency_ms=(time.perf_counter() - start) * 1000,
        )


class TextSTT:
    """No audio: for typed input and tests. ``transcribe`` is not used; the text goes straight in."""

    def transcribe(self, audio: np.ndarray, sample_rate: int, language: str | None = None) -> Transcript:
        raise RuntimeError("stt.backend is 'text': send typed text, not audio")


def make_stt(cfg: STTSettings, language: str, kb: KBView | None = None) -> SpeechToText:
    if cfg.backend == "text":
        return TextSTT()
    prompt = kb_prompt(kb, cfg.max_prompt_names) if (kb is not None and cfg.bias_with_kb_names) else None
    return FasterWhisperSTT(cfg, language, prompt)
