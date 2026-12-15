"""Typed settings from config/settings.yaml (all tunables) and .env (secrets only)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

MODULE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = MODULE_ROOT / "config" / "settings.yaml"


def _resolve(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (MODULE_ROOT / path).resolve()


ModulePath = Annotated[Path, BeforeValidator(_resolve)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RagSettings(_Section):
    mode: Literal["http", "inprocess"]
    url: str
    timeout_s: float


class KBSettings(_Section):
    faculty_json: ModulePath
    gazetteer: ModulePath


class MemorySettings(_Section):
    session_idle_s: float
    max_turns: int
    send_last_entities: bool
    send_prior_entities: bool
    max_prior_entities: int
    option_match_min: float
    max_parts: int
    origins_file: ModulePath | None = None


class NamesSettings(_Section):
    enabled: bool
    auto_min: float
    ask_min: float
    margin: float
    max_options: int


class TaskPrompts(_Section):
    ask_recipient_message: str
    ask_recipient_meeting: str
    which_one: str
    ask_message: str
    ask_visitor_name: str
    ask_contact: str
    ask_day: str
    ask_time: str
    ask_ampm: str
    ask_purpose: str
    bad_day: str
    bad_time: str
    bad_contact: str
    confirm_message: str
    confirm_meeting: str
    sent_message: str
    sent_meeting: str
    cancelled: str
    gave_up: str
    option_yes: str
    option_no: str
    option_skip: str


class TaskSettings(_Section):
    enabled: bool
    idle_s: float
    max_retries: int
    requests: ModulePath
    webhook_timeout_s: float
    meeting_days: list[str]
    meeting_earliest: str
    meeting_latest: str
    prompts: TaskPrompts


class HandoffSettings(_Section):
    option_label: str
    ask_again_label: str
    coordinator_option_label: str  # the button when the receptionist is away
    coordinator_offer_prompt: str  # "{name}" is the programme coordinator
    offer_prompt: str
    confirmed_message: str
    declined_message: str
    unavailable_message: str
    tickets: ModulePath
    webhook_timeout_s: float


class TranslatorSettings(_Section):
    backend: Literal["ct2", "nllb", "none"]  # ct2: NLLB converted to CTranslate2 int8 (fast); nllb: plain transformers;
    #                                          none: no translator (Indian-language questions get a polite "can't yet")
    model: str  # NLLB-200: a Hugging Face id or a local folder (the tokenizer, and the source for the ct2 conversion)
    ct2_dir: ModulePath  # the converted model; made from `model` automatically the first time (about 90 s)
    compute_type: str  # int8 | int8_float32 | float32
    threads: int  # CPU threads per translation (0: all)
    device: str
    num_beams: int  # fewer beams: a little faster for almost the same translation
    nbest: int  # alternatives kept per sentence (the first that passes the checks is used); the beam is at least this wide
    max_new_tokens: int
    warmup: bool  # load it in the background when the service starts, so the first visitor never waits for it


class LanguageSettings(_Section):
    enabled: bool
    supported: list[str]  # codes; "en" first
    min_script_share: float  # share of a text's letters in one Indian script that makes it that language
    romanized: bool  # recognise Hindi/Kannada/... typed in English letters (answered in the language's own script)
    sticky_max_words: int  # a reply this short ("yes", "3") keeps the language the visitor was speaking
    verify: bool  # numbers, emails and room numbers in a translation must equal the English answer's
    cache_size: int
    names_cache: ModulePath  # how names are written in each script; filled as people are met
    translations_cache: ModulePath  # every translation made, kept between runs (the same sentences come up all day)
    translator: TranslatorSettings


class IndicTTSSettings(_Section):
    backend: Literal["mms", "none"]  # Meta MMS-TTS (offline, one small model per language); none: browser voice
    device: str
    models: dict[str, str]  # language code -> Hugging Face id
    speaking_rate: float
    max_loaded: int  # voices kept in memory at once (each is ~150 MB); the least recently used is dropped first.
    #                  0 = automatic: all five on a computer with 12 GB or more, fewer on a smaller one
    preload: list[str]  # languages whose voice is loaded in the background when the service starts (none: on first use)
    reserve_mb: int  # preloading stops while less than this much memory is free, so the other models keep their room


class SpeechSettings(_Section):
    language: str
    rooms_as_digits: bool
    spell_codes: bool


class STTSettings(_Section):
    backend: Literal["faster_whisper", "text"]
    model: str
    fast_model: str  # English: a small model (a few seconds); "" = use `model` for everything
    detect_model: str  # which language is spoken: a tiny model (about 1 s); "" = use `fast_model`
    cpu_threads: int  # 0 = most of the cores
    switch_confidence: float  # the audio overrules the language on screen when it is at least this sure of another one
    languages: list[str]  # the languages it may hear (it picks the likeliest of these by itself); one entry: that language only
    device: str
    compute_type: str
    beam_size: int
    bias_with_kb_names: bool
    max_prompt_names: int


class TTSSettings(_Section):
    backend: Literal["piper", "pyttsx3", "none"]
    piper_voice: ModulePath
    pyttsx3_rate: int
    indic: IndicTTSSettings


class AudioSettings(_Section):
    sample_rate: int
    silence_threshold: float
    end_silence_s: float
    max_utterance_s: float
    start_timeout_s: float


class MetricsSettings(_Section):
    turn_log: ModulePath
    report: ModulePath
    target_latency_p95_ms: float
    target_completion_rate: float = Field(ge=0, le=1)


class ApiSettings(_Section):
    host: str
    port: int


class Secrets(_Section):
    receptionist_webhook_url: str | None = None


class Settings(_Section):
    rag: RagSettings
    kb: KBSettings
    memory: MemorySettings
    names: NamesSettings
    language: LanguageSettings
    tasks: TaskSettings
    handoff: HandoffSettings
    speech: SpeechSettings
    stt: STTSettings
    tts: TTSSettings
    audio: AudioSettings
    metrics: MetricsSettings
    api: ApiSettings
    secrets: Secrets = Secrets()


def load_settings(path: Path | None = None, env_file: Path | None = None) -> Settings:
    path = path or Path(os.environ.get("VM_SETTINGS_PATH", DEFAULT_SETTINGS_PATH))
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if "secrets" in raw:
        raise ValueError(f"{path}: secrets belong in .env, not in the settings file")
    env = {**dotenv_values(env_file or MODULE_ROOT / ".env"), **os.environ}
    raw["secrets"] = {"receptionist_webhook_url": env.get("RECEPTIONIST_WEBHOOK_URL") or None}
    return Settings.model_validate(raw)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
