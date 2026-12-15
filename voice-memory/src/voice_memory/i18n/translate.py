"""Machine translation between English and the five Indian languages, offline.

``NllbTranslator`` runs Meta's NLLB-200 (distilled, 600M parameters) on this computer: the visitor's words never leave
it. The model is loaded the first time it is needed (or in the background at start-up, ``language.translator.warmup``),
so the service starts quickly. One translation at a time per process (a lock), because the model is not re-entrant.

The class knows nothing about faculty names, room numbers or what a good answer looks like: that is the job of
``interpreter.Interpreter``, which protects what must not change and checks what came back.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Protocol

from voice_memory.config import TranslatorSettings
from voice_memory.i18n.languages import LANGUAGES

log = logging.getLogger(__name__)


class TranslatorUnavailable(RuntimeError):
    """No translator is loaded (switched off, model missing, or still loading)."""


class Translator(Protocol):
    @property
    def ready(self) -> bool: ...

    def translate(self, texts: list[str], src: str, tgt: str) -> list[str]:
        """Each text from language code ``src`` to ``tgt`` (codes like "en", "kn"), same order."""
        ...


class NoTranslator:
    ready = False

    def translate(self, texts: list[str], src: str, tgt: str) -> list[str]:
        raise TranslatorUnavailable("language.translator.backend is 'none'")


class NllbTranslator:
    def __init__(self, cfg: TranslatorSettings):
        self._cfg = cfg
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._model = None
        self._tokenizer = None
        self._error: str | None = None
        self._loading = False

    @property
    def ready(self) -> bool:
        return self._model is not None

    @property
    def error(self) -> str | None:
        return self._error

    def warm_up(self, background: bool = True) -> None:
        if background:
            threading.Thread(target=self._load_safely, daemon=True, name="nllb-warmup").start()
        else:
            self._load_safely()

    def _load_safely(self) -> None:
        try:
            self._load()
        except Exception as exc:  # noqa: BLE001 - reported through /health; visitors get a polite fallback
            self._error = f"{type(exc).__name__}: {exc}"
            log.error("translator could not load: %s", self._error)

    def _load(self) -> None:
        with self._load_lock:
            if self._model is not None:
                return
            self._loading = True
            import torch
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(self._cfg.model)
            model = AutoModelForSeq2SeqLM.from_pretrained(self._cfg.model)  # noqa: E501
            model.eval().to(self._cfg.device)
            torch.set_num_threads(max(1, torch.get_num_threads()))
            self._tokenizer, self._model = tokenizer, model
            self._loading = False
            log.info("translator ready: %s on %s", self._cfg.model, self._cfg.device)

    def translate(self, texts: list[str], src: str, tgt: str) -> list[str]:
        if not texts:
            return []
        if self._model is None:
            self._load()
        import torch

        tok = self._tokenizer
        tok.src_lang = LANGUAGES[src].nllb
        out: list[str] = []
        with self._lock, torch.inference_mode():
            for i in range(0, len(texts), 8):
                batch = texts[i : i + 8]
                enc = tok(batch, return_tensors="pt", padding=True, truncation=True, max_length=256).to(self._cfg.device)
                longest = int(enc["input_ids"].shape[1])
                generated = self._model.generate(
                    **enc,
                    forced_bos_token_id=tok.convert_tokens_to_ids(LANGUAGES[tgt].nllb),
                    num_beams=self._cfg.num_beams,
                    max_new_tokens=min(self._cfg.max_new_tokens, int(longest * 2.2) + 16),
                    no_repeat_ngram_size=4,
                )
                out.extend(tok.batch_decode(generated, skip_special_tokens=True))
        return [t.strip() for t in out]


class Ct2Translator(NllbTranslator):
    """The same NLLB model run by CTranslate2 in int8: several times faster on a CPU, about the same quality.

    The converted copy lives in ``ct2_dir``; if it is not there yet it is made from ``model`` the first time the
    translator loads (once; needs about 3 GB of free memory for those 90 seconds, because it reads the full model).
    From then on only CTranslate2 and SentencePiece are loaded: no PyTorch, no transformers, which keeps the memory use
    (about 1 GB) low on a small computer."""

    def _load(self) -> None:
        with self._load_lock:
            if self._model is not None:
                return
            import ctranslate2
            import sentencepiece as spm
            from huggingface_hub import hf_hub_download

            out = self._cfg.ct2_dir
            if not (out / "model.bin").exists():
                log.info("converting %s to CTranslate2 (once, about 90 s) ...", self._cfg.model)
                out.parent.mkdir(parents=True, exist_ok=True)
                ctranslate2.converters.TransformersConverter(self._cfg.model).convert(
                    str(out), quantization=self._cfg.compute_type, force=True)
            local = Path(self._cfg.model)
            spm_path = local / "sentencepiece.bpe.model" if local.is_dir() else Path(
                hf_hub_download(self._cfg.model, "sentencepiece.bpe.model"))
            self._tokenizer = spm.SentencePieceProcessor(model_file=str(spm_path))
            self._model = ctranslate2.Translator(
                str(out), device=self._cfg.device, compute_type=self._cfg.compute_type,
                intra_threads=self._cfg.threads, inter_threads=1)
            log.info("translator ready: %s (ctranslate2 %s)", out, self._cfg.compute_type)

    def translate(self, texts: list[str], src: str, tgt: str) -> list[str]:
        return [alts[0] if alts else "" for alts in self.translate_nbest(texts, src, tgt, 1)]

    def translate_nbest(self, texts: list[str], src: str, tgt: str, n: int = 3) -> list[list[str]]:
        """The model's ``n`` best translations of each text, best first (the caller picks the first that checks out)."""
        if not texts:
            return []
        if self._model is None:
            self._load()
        sp = self._tokenizer
        source_lang, target = LANGUAGES[src].nllb, LANGUAGES[tgt].nllb
        sources = [[source_lang, *sp.encode(t, out_type=str)[:254], "</s>"] for t in texts]  # NLLB's own recipe
        with self._lock:
            results = self._model.translate_batch(
                sources, target_prefix=[[target]] * len(sources), beam_size=max(n, self._cfg.num_beams),
                num_hypotheses=n, max_decoding_length=self._cfg.max_new_tokens, no_repeat_ngram_size=4,
                max_batch_size=8)
        out: list[list[str]] = []
        for r in results:
            alts = []
            for hyp in r.hypotheses:
                if hyp and hyp[0] == target:
                    hyp = hyp[1:]
                alts.append(sp.decode(hyp).strip())
            out.append(alts)
        return out


def make_translator(cfg: TranslatorSettings) -> Translator:
    if cfg.backend in ("ct2", "nllb"):
        t = (Ct2Translator if cfg.backend == "ct2" else NllbTranslator)(cfg)
        if cfg.warmup:
            t.warm_up()
        return t
    return NoTranslator()
