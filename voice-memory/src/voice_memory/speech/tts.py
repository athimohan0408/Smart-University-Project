"""Text-to-speech. Pluggable: ``tts.backend`` = piper (offline neural) | pyttsx3 (OS voice) | none.

``synthesize`` returns 16-bit mono WAV bytes, so the kiosk can play them locally and the UI can
receive them over HTTP. The text is passed through :func:`speakable` first.
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
import threading
import time
import wave
import wave as wave_mod
from typing import Protocol

from pydantic import BaseModel

from voice_memory.config import SpeechSettings, TTSSettings
from voice_memory.speech.speakable import speakable


log = logging.getLogger(__name__)


class Speech(BaseModel):
    text: str  # what was actually spoken (after speakable)
    wav: bytes | None
    latency_ms: float


class TextToSpeech(Protocol):
    def wav(self, text: str) -> bytes | None: ...


class PiperTTS:
    def __init__(self, cfg: TTSSettings):
        from piper import PiperVoice  # optional extra: pip install -e .[tts]

        if not cfg.piper_voice.exists():
            raise FileNotFoundError(f"Piper voice not found: {cfg.piper_voice} (see README, 'Speech models')")
        self._voice = PiperVoice.load(str(cfg.piper_voice))

    def wav(self, text: str) -> bytes:
        buf = io.BytesIO()
        # piper-tts >= 1.3 names it synthesize_wav; older releases write the WAV from synthesize.
        write = getattr(self._voice, "synthesize_wav", None) or self._voice.synthesize
        with wave.open(buf, "wb") as out:
            write(text, out)
        return buf.getvalue()


class Pyttsx3TTS:
    def __init__(self, cfg: TTSSettings):
        import pyttsx3  # optional extra: pip install -e .[tts-basic]

        self._engine = pyttsx3.init()
        self._engine.setProperty("rate", cfg.pyttsx3_rate)

    def wav(self, text: str) -> bytes:
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            self._engine.save_to_file(text, path)
            self._engine.runAndWait()
            with open(path, "rb") as fh:
                return fh.read()
        finally:
            os.unlink(path)


class NoTTS:
    """Screen only (or tests): no audio."""

    def wav(self, text: str) -> None:
        return None


class Speaker:
    def __init__(self, engine: TextToSpeech, speech: SpeechSettings, indic: "IndicVoices | None" = None):
        self._engine = engine
        self._speech = speech
        self._indic = indic

    def say(self, text: str, lang: str = "en") -> Speech:
        """``lang`` other than English: ``text`` is already written for a voice (the interpreter spelled out digits, codes
        and names in the language's own script), so it is spoken as it is, by the Indian-language voice for ``lang``."""
        start = time.perf_counter()
        if lang != "en":
            audio = self._indic.wav(text, lang) if self._indic is not None else None
            return Speech(text=text, wav=audio, latency_ms=(time.perf_counter() - start) * 1000)
        spoken = speakable(text, rooms_as_digits=self._speech.rooms_as_digits, spell_codes=self._speech.spell_codes)
        audio = self._engine.wav(spoken)
        return Speech(text=spoken, wav=audio, latency_ms=(time.perf_counter() - start) * 1000)

    @property
    def indic_ready(self) -> bool:
        return self._indic is not None


class IndicVoices:
    """Hindi, Kannada, Malayalam, Telugu and Tamil voices: Meta's MMS-TTS (VITS), one small offline model per language,
    loaded the first time that language is spoken. Needs ``transformers`` and ``torch`` (already installed for rag-core)."""

    def __init__(self, cfg):
        self._cfg = cfg
        self._models: dict[str, tuple] = {}
        self._lock = threading.Lock()

    def wav(self, text: str, lang: str) -> bytes | None:
        model_id = self._cfg.models.get(lang)
        if not model_id or not text.strip():
            return None
        try:
            import numpy as np
            import torch
            from transformers import AutoTokenizer, VitsModel

            with self._lock:
                if lang not in self._models:
                    while len(self._models) >= max(1, self._cfg.max_loaded):  # least recently used out first
                        self._models.pop(next(iter(self._models)))
                    tok = AutoTokenizer.from_pretrained(model_id)
                    model = VitsModel.from_pretrained(model_id).eval().to(self._cfg.device)
                    self._models[lang] = (tok, model)
                else:
                    self._models[lang] = self._models.pop(lang)  # now the most recently used
                tok, model = self._models[lang]
                inputs = tok(text, return_tensors="pt").to(self._cfg.device)
                with torch.inference_mode():
                    wave = model(**inputs).waveform[0].cpu().numpy()
            pcm = (np.clip(wave, -1, 1) * 32767).astype(np.int16)
            buf = io.BytesIO()
            with wave_mod.open(buf, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(int(model.config.sampling_rate))
                out.writeframes(pcm.tobytes())
            return buf.getvalue()
        except Exception as exc:  # noqa: BLE001 - no voice for this language: the browser's voice is used instead
            log.warning("no %s voice: %s", lang, exc)
            return None


def make_tts(cfg: TTSSettings, speech: SpeechSettings) -> Speaker:
    engine: TextToSpeech = {"piper": PiperTTS, "pyttsx3": Pyttsx3TTS}.get(cfg.backend, lambda _: NoTTS())(cfg)
    indic = IndicVoices(cfg.indic) if cfg.indic.backend == "mms" else None
    return Speaker(engine, speech, indic)
